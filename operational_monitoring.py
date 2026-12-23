"""Non-blocking source-health tracking and operational quality alerts.

The crawler and data-quality jobs must keep running when monitoring itself fails.
This module therefore contains no network calls and does not own any repository
files.  Callers keep the returned dictionaries in their existing persistent
state (currently ``sent.json``), and inject a sender only after an alert batch
has been planned.

Two distinctions are deliberate:

* A successful fetch with zero entries is ``empty``, not a network failure.
  Repeated empty responses are useful only for ordinary news feeds. Sources
  explicitly marked low-frequency are silent until collection itself fails.
* Detecting an alert and recording a successful notification are separate.
  If Telegram fails, ``last_notified_at`` is not advanced and the next run can
  retry instead of silently losing the warning.

운영자에게 나가는 문장은 네 조각으로 나뉜다 — 무슨 일이 있었나(``title`` ·
``detail``), 서비스 영향(``impact``), 내가 할 일(``action``), 그리고 마지막에
기술 상세(``technical``).  표시 등급(``level``)은 심각도(``severity``)와 다른
축이다: severity 는 얼마나 급한가를, level 은 **사람이 손을 대야 하는가**를
말한다.  자동으로 걸러진 품질 관리가 ``critical`` 로 찍혀 수집이 죽은 것과 같은
모양으로 나가던 것이 이 분리의 이유다.

같은 상태를 회차마다 다시 알리지 않도록 ``fingerprint`` 를 둔다.  값이 있으면
쿨다운이 지나도 **지문이 달라졌을 때만** 다시 부른다.  지문은 반복을 줄이기만
하며, 지문이 달라졌다고 쿨다운을 건너뛰지는 않는다.

알림은 세 갈래로 나간다(``delivery``). 2026-09-13~27 운영 알림 58통 중 사람이
실제로 손댈 일은 한 건이었고, 나머지는 새벽에도 울리는 '자동으로 처리됐습니다'와
그 '해결됨'이었다 — 그러면 진짜 🚨 도 안 읽힌다.

* ``immediate`` — 사람이 손대야 풀리고 기다리면 손해인 것만 바로 보낸다(브리핑 발송
  실패, Gemini 결제·한도·설정, 수집·사이트 연속 실패, 주간 판세 미발송).
* ``digest`` — 자동으로 처리됐거나 급하지 않은 것. 하루 한 번 요약
  (:mod:`operational_digest`)에 모인다. 따로 울리지 않고 '해결됨'도 없다.
* ``dev`` — 운영자가 할 수 있는 일이 없는 개발 점검 항목. 월요일 요약에만 싣는다.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import inspect
import json
from typing import Callable, Iterable, Mapping, Sequence


STATE_VERSION = 1
DEFAULT_ALERT_COOLDOWN = timedelta(hours=24)
KST = timezone(timedelta(hours=9))
_SEVERITY_RANK = {"info": 0, "warning": 1, "critical": 2}


# ── 운영자 등급 ─────────────────────────────────────────────────────────────
#
# ``severity`` 는 그대로 둔다 — 중복 억제·에스컬레이션이 쓰는 **내부** 순위이고
# 상태 파일에 이미 쌓여 있다. 문제는 그 값이 운영자 화면에도 그대로 나왔다는
# 것이다. 자동으로 잘 걸러진 품질 관리(아카이브 격리)가 ``critical`` 로 찍혀
# 수집이 죽은 것과 같은 모양이 됐다(실측 2026-08-22 sent.json).
#
# 운영자가 5초 안에 얻어야 하는 답은 심각도가 아니라 **내가 할 일이 있나** 다.
# 그래서 표시 등급을 따로 둔다. severity 는 얼마나 급한가, level 은 누가 손을
# 대야 하는가를 말한다 — 둘은 같은 축이 아니다.
LEVEL_ACTION = "action"        # 🚨 조치 필요 — 자동 복구되지 않은 실제 실패
LEVEL_ATTENTION = "attention"  # ⚠️ 확인 필요 — 자동 처리됨, 서비스는 정상
LEVEL_INFO = "info"            # ℹ️ 정보
LEVEL_RESOLVED = "resolved"    # ✅ 해결됨 — 스스로 정상으로 돌아왔다

_LEVEL_LABELS = {
    LEVEL_ACTION: ("🚨", "조치 필요"),
    LEVEL_ATTENTION: ("⚠️", "확인 필요"),
    LEVEL_INFO: ("ℹ️", "정보"),
    LEVEL_RESOLVED: ("✅", "해결됨"),
}
# 같은 뜻을 열 군데에서 다르게 쓰면 운영자는 매번 다시 읽는다. 자주 쓰는 문장만
# 여기 모은다 — 상황별 문장은 그 상황을 아는 곳에서 쓰는 편이 정확하다.
IMPACT_NONE = "없음 — 뉴스 수집과 서비스는 정상입니다."

DELIVERY_IMMEDIATE = "immediate"
DELIVERY_DIGEST = "digest"
DELIVERY_DEV = "dev"
_DELIVERIES = frozenset({DELIVERY_IMMEDIATE, DELIVERY_DIGEST, DELIVERY_DEV})
# 운영자가 할 수 있는 일이 없는 항목. 판정 모듈의 문장이 "컷을 올려야 한다" 같은
# 개발자 문장이라 운영 채널에 섞이면 전체가 안 읽힌다.
_DEV_KEY_PREFIXES = ("issue-candidate:",)
_DEV_KEYS = frozenset({"quality:tracking-rate"})


def default_delivery(key: str, level: str) -> str:
    """갈래를 적지 않은 알림의 기본값: 개발 점검 → dev, 조치 필요 → 즉시, 나머지 → 요약."""
    if str(key).startswith(_DEV_KEY_PREFIXES) or key in _DEV_KEYS:
        return DELIVERY_DEV
    if level == LEVEL_ACTION:
        return DELIVERY_IMMEDIATE
    return DELIVERY_DIGEST
ACTION_NONE = "필요 없음 — 자동으로 처리됐습니다."
ACTION_WATCH = "필요 없음 — 같은 알림이 계속 늘어나면 확인해 주세요."


def default_level(severity: str) -> str:
    """등급을 적지 않은 알림의 기본값. 옛 호출부는 이 규칙으로 그대로 산다."""
    if severity == "critical":
        return LEVEL_ACTION
    if severity == "info":
        return LEVEL_INFO
    return LEVEL_ATTENTION


def _utc_now(now: datetime | None = None) -> datetime:
    value = now or datetime.now(timezone.utc)
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _iso(now: datetime | None = None) -> str:
    return _utc_now(now).isoformat(timespec="seconds")


def _parse_time(value: object) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


# 피드가 한 페이지를 통째로 주고도 쓸 수 있는 항목이 0건이면 형식이 바뀐 것이다.
# 항목 수가 적을 때는 정상적으로도 전건이 걸러질 수 있으므로 바닥을 둔다.
UNUSABLE_ENTRY_FLOOR = 5
# 실측 2026-08-02~17, 감시 대상 18개 출처의 발행 간격: p50 3일 · p95 5일 · 최대 5일.
# 관측 상한의 약 3배로 잡아 현재 0/18 이 걸리게 한다. 관측 창이 15일이라 그보다
# 긴 정상 공백은 확인할 수 없었다 — 낮추기 전에 더 긴 창으로 다시 재야 한다.
STALE_FEED_DAYS = 14
LOW_FREQUENCY_PROFILE = "low_frequency"
SOURCE_FAILURE_ALERT_AFTER = timedelta(hours=24)
SOURCE_FAILURE_CRITICAL_AFTER = timedelta(hours=72)


def _nonnegative_int(value: object) -> int:
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


# 파일 종류 표시만 틀린 경고. 서버가 RSS 를 `text/html` 로 보내거나 인코딩 선언이
# 실제와 다르면 feedparser 는 bozo 를 세우지만 항목은 그대로 다 읽는다. 실측
# 2026-09-13~27 DOE: 경고 6번·해결 6번이 나갔는데 매번 기사 10건 중 10건을 읽었다
# (`usable=10/10`). energy.gov 가 두 표시를 번갈아 보내서 켜졌다 꺼졌다 했을 뿐이다.
# 항목을 다 읽은 경우에만 무시한다 — 하나라도 빠지면 그대로 부분 장애다.
BENIGN_BOZO_MARKERS = ("is not an XML media type", "document declared as")


def benign_bozo(observation: Mapping) -> bool:
    exception = str(observation.get("bozo_exception") or "")
    entries = _nonnegative_int(observation.get("entries"))
    usable = _nonnegative_int(observation.get("usable"))
    return (entries > 0 and usable >= entries
            and any(marker in exception for marker in BENIGN_BOZO_MARKERS))


def _days_since(value: object, now: datetime) -> int | None:
    """Whole days between an ISO timestamp and ``now``; ``None`` if unusable."""
    text = str(value or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return max(0, (now - parsed).days)


def _source_specs(expected_sources: object) -> dict[str, dict[str, str]]:
    """Normalize source definitions to monitoring specifications.

    Accepted forms intentionally match the crawler's existing constants:
    mappings, strings, or dictionaries containing ``name`` and optionally
    ``kind``/``source_kind``.  A direct-board source is ``official``; other
    feeds default to ``feed``.
    """
    if isinstance(expected_sources, Mapping):
        out: dict[str, dict[str, str]] = {}
        for name, value in expected_sources.items():
            if not str(name).strip():
                continue
            if isinstance(value, Mapping):
                kind = value.get("source_kind") or (
                    "official" if value.get("kind") else "feed")
                profile = str(value.get("monitoring_profile") or "").strip()
            else:
                kind = value
                profile = ""
            out[str(name)] = {
                "kind": "official" if str(kind) == "official" else "feed",
                "monitoring_profile": profile,
            }
        return out

    out = {}
    if not isinstance(expected_sources, Iterable) or isinstance(expected_sources, (str, bytes)):
        return out
    for item in expected_sources:
        if isinstance(item, str):
            out[item] = {"kind": "feed", "monitoring_profile": ""}
        elif isinstance(item, Mapping) and item.get("name"):
            kind = item.get("source_kind") or ("official" if item.get("kind") else "feed")
            out[str(item["name"])] = {
                "kind": "official" if kind == "official" else "feed",
                "monitoring_profile": str(item.get("monitoring_profile") or "").strip(),
            }
    return out


def source_observations(snapshot: Mapping | None,
                        expected_sources: object = None) -> list[dict]:
    """Turn the crawler's ``source_yield`` snapshot into explicit observations.

    ``snapshot`` supports the existing ``counts``, ``kept`` and ``errors``
    fields.  A future/precise collector may additionally supply ``success`` as
    a source-name-to-bool mapping.  An expected source missing from every field
    is recorded as a failure rather than disappearing from monitoring.
    """
    snapshot = snapshot if isinstance(snapshot, Mapping) else {}
    counts = snapshot.get("counts") if isinstance(snapshot.get("counts"), Mapping) else {}
    kept = snapshot.get("kept") if isinstance(snapshot.get("kept"), Mapping) else {}
    errors = snapshot.get("errors") if isinstance(snapshot.get("errors"), Mapping) else {}
    success = snapshot.get("success") if isinstance(snapshot.get("success"), Mapping) else {}
    diagnostics = (snapshot.get("diagnostics")
                   if isinstance(snapshot.get("diagnostics"), Mapping) else {})
    specs = _source_specs(expected_sources)
    names = set(specs) | {str(k) for field in (counts, kept, errors, success, diagnostics)
                          for k in field}

    observations = []
    for name in sorted(names):
        spec = specs.get(name, {"kind": "feed", "monitoring_profile": ""})
        present = any(name in field
                      for field in (counts, kept, errors, success, diagnostics))
        error = str(errors.get(name) or "").strip()
        explicitly_failed = success.get(name) is False
        ok = present and not error and not explicitly_failed
        count = _nonnegative_int(counts.get(name))
        status = "failed" if not ok else ("empty" if count == 0 else "ok")
        if not present:
            error = "source was not observed in this collection run"
        elif explicitly_failed and not error:
            error = "collector reported failure"
        row = diagnostics.get(name)
        row = row if isinstance(row, Mapping) else {}
        observations.append({
            "name": name,
            "kind": spec["kind"],
            "monitoring_profile": spec["monitoring_profile"],
            "status": status,
            "count": count,
            "kept": _nonnegative_int(kept.get(name)),
            "error": error[:240],
            # 부분 장애 계기. 옛 스냅샷에는 없으므로 전부 선택 항목이다.
            "bozo": bool(row.get("bozo")),
            "bozo_exception": str(row.get("bozo_exception") or "")[:200],
            "entries": _nonnegative_int(row.get("entries")),
            "usable": _nonnegative_int(row.get("usable")),
            "newest_pub": str(row.get("newest_pub") or "").strip(),
            "has_diagnostics": bool(row),
        })
    return observations


def update_source_health(previous: Mapping | None,
                         observations: Iterable[Mapping],
                         now: datetime | None = None) -> dict:
    """Apply one collection run to persistent source health.

    Malformed observations are ignored.  Sources not included in this run are
    preserved unchanged because some collectors are intentionally scheduled at
    different times.
    """
    checked_at = _iso(now)
    old_sources = previous.get("sources") if isinstance(previous, Mapping) else {}
    old_sources = old_sources if isinstance(old_sources, Mapping) else {}
    sources = {str(name): dict(row) for name, row in old_sources.items()
               if isinstance(row, Mapping)}

    for observation in observations:
        if not isinstance(observation, Mapping):
            continue
        name = str(observation.get("name") or "").strip()
        if not name:
            continue
        status = str(observation.get("status") or "failed")
        if status not in {"ok", "empty", "failed"}:
            status = "failed"
        count = _nonnegative_int(observation.get("count"))
        kept = _nonnegative_int(observation.get("kept"))
        row = dict(sources.get(name) or {})
        row.setdefault("first_checked_at", checked_at)
        row.update({
            "name": name,
            "kind": "official" if observation.get("kind") == "official" else "feed",
            "last_checked_at": checked_at,
            "last_status": status,
            "last_count": count,
            "last_kept_count": kept,
            "checks": _nonnegative_int(row.get("checks")) + 1,
            "monitoring_profile": str(
                observation.get("monitoring_profile") or row.get("monitoring_profile") or ""
            ).strip(),
        })

        if observation.get("has_diagnostics"):
            entries = _nonnegative_int(observation.get("entries"))
            usable = _nonnegative_int(observation.get("usable"))
            row.update({"last_entries": entries, "last_usable": usable})
            newest = str(observation.get("newest_pub") or "").strip()
            if newest:
                # 뒤로 가지 않는다 — 어떤 실행이 일부만 읽어 와도 그 피드가
                # 갑자기 오래된 것으로 보이면 안 된다.
                row["last_newest_pub"] = max(newest, str(row.get("last_newest_pub") or ""))
            if observation.get("bozo") and not benign_bozo(observation):
                row["consecutive_bozo"] = _nonnegative_int(row.get("consecutive_bozo")) + 1
                row["last_bozo_exception"] = str(
                    observation.get("bozo_exception") or "")[:200]
            else:
                row["consecutive_bozo"] = 0
                row["last_bozo_exception"] = ""
            if entries >= UNUSABLE_ENTRY_FLOOR and usable == 0 and status != "failed":
                row["consecutive_unusable"] = _nonnegative_int(
                    row.get("consecutive_unusable")) + 1
            else:
                row["consecutive_unusable"] = 0

        if status == "failed":
            prior_failures = _nonnegative_int(row.get("consecutive_failures"))
            row["consecutive_failures"] = prior_failures + 1
            row["consecutive_empty"] = 0
            row.pop("empty_started_at", None)
            if prior_failures == 0 or not row.get("failure_started_at"):
                row["failure_started_at"] = checked_at
            row["failures"] = _nonnegative_int(row.get("failures")) + 1
            row["last_failure_at"] = checked_at
            row["last_error"] = str(observation.get("error") or "unknown error")[:240]
        else:
            row["consecutive_failures"] = 0
            row.pop("failure_started_at", None)
            row["successes"] = _nonnegative_int(row.get("successes")) + 1
            row["last_success_at"] = checked_at
            row["last_error"] = ""
            if status == "empty":
                prior_empty = _nonnegative_int(row.get("consecutive_empty"))
                row["consecutive_empty"] = prior_empty + 1
                if prior_empty == 0 or not row.get("empty_started_at"):
                    row["empty_started_at"] = checked_at
            else:
                row["consecutive_empty"] = 0
                row.pop("empty_started_at", None)
                row["last_nonempty_at"] = checked_at
        sources[name] = row

    return {"version": STATE_VERSION, "updated_at": checked_at, "sources": sources}


def ingest_source_snapshot(previous: Mapping | None, snapshot: Mapping | None,
                           expected_sources: object = None,
                           now: datetime | None = None) -> tuple[dict, bool]:
    """Idempotently ingest ``sent.json[source_yield]``.

    GitHub Actions retries can execute a monitoring hook twice without running
    the crawler again.  ``source_yield.at`` is the run identity; old snapshots
    without that field get a deterministic content hash instead.
    """
    previous_dict = dict(previous) if isinstance(previous, Mapping) else {
        "version": STATE_VERSION, "sources": {}}
    if not isinstance(snapshot, Mapping) or not snapshot:
        return previous_dict, False
    snapshot_id = str(snapshot.get("at") or "").strip()
    if not snapshot_id:
        try:
            payload = json.dumps(snapshot, ensure_ascii=False, sort_keys=True, default=str)
        except (TypeError, ValueError):
            payload = repr(snapshot)
        snapshot_id = "sha256:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()
    if previous_dict.get("last_snapshot_id") == snapshot_id:
        return previous_dict, False
    result = update_source_health(
        previous_dict, source_observations(snapshot, expected_sources), now=now)
    result["last_snapshot_id"] = snapshot_id
    return result, True


@dataclass(frozen=True)
class AlertSignal:
    """운영자 한 명이 읽는 한 건의 알림.

    필드 순서는 **의미 순서**다 — 무슨 일이(title/detail), 서비스에 영향이
    있는지(impact), 내가 할 일이 있는지(action), 그리고 마지막에 기술
    상세(technical). 새 필드는 전부 뒤에 붙였으므로 위치 인자로 만드는 기존
    호출부는 그대로 동작한다.
    """

    key: str
    scope: str
    title: str
    detail: str
    severity: str = "warning"
    observation_id: str = ""
    min_occurrences: int = 2
    # 아래 넷이 운영자 문장이다. 비워 두면 옛 동작(제목+상세만)으로 렌더링된다.
    impact: str = ""
    action: str = ""
    technical: str = ""
    level: str = ""
    # 상태 동일성 지문. 이 값이 있으면 **내용이 달라졌을 때만** 다시 알린다.
    # 비어 있으면 예전처럼 쿨다운마다 다시 알린다(진행 중인 장애의 기본값).
    fingerprint: str = ""
    # False 면 쿨다운이 지나고 지문이 달라져도 되풀이하지 않는다 — 달라진 것이
    # 나아진 것뿐이라 새로 알릴 것이 없다고 신호 쪽이 아는 경우다. 첫 통지·심각도
    # 상승·해결 뒤 재발은 이 값과 상관없이 알린다.
    renotify: bool = True
    # 어느 갈래로 나가나(모듈 설명). 비우면 default_delivery 가 정한다.
    delivery: str = ""

    def normalized(self) -> "AlertSignal":
        severity = self.severity if self.severity in _SEVERITY_RANK else "warning"
        level = self.level if self.level in _LEVEL_LABELS else default_level(severity)
        key = str(self.key).strip()
        delivery = (self.delivery if self.delivery in _DELIVERIES
                    else default_delivery(key, level))
        return AlertSignal(
            key=str(self.key).strip(),
            scope=str(self.scope or "quality").strip(),
            title=str(self.title).strip()[:120],
            detail=str(self.detail).strip()[:700],
            severity=severity,
            observation_id=str(self.observation_id).strip(),
            min_occurrences=max(1, int(self.min_occurrences or 1)),
            impact=str(self.impact or "").strip()[:300],
            action=str(self.action or "").strip()[:300],
            technical=str(self.technical or "").strip()[:700],
            level=level,
            fingerprint=str(self.fingerprint or "").strip()[:200],
            renotify=bool(self.renotify),
            delivery=delivery,
        )


def source_health_signals(health: Mapping | None, *,
                          failure_threshold: int = 2,
                          empty_threshold: int = 3,
                          bozo_threshold: int = 2,
                          unusable_threshold: int = 2,
                          stale_days: int = STALE_FEED_DAYS,
                          failure_alert_after: timedelta = SOURCE_FAILURE_ALERT_AFTER,
                          failure_critical_after: timedelta = SOURCE_FAILURE_CRITICAL_AFTER,
                          now: datetime | None = None) -> list[AlertSignal]:
    """Create distinct alerts for hard failures, empty runs and partial faults.

    The partial-fault rules deliberately avoid the ``counts>0 / kept==0`` trap:
    that combination is an ordinary quiet day (measured 2026-08-08 — four boards
    returned 10/15/10/10 items and every one fell out at the freshness cutoff).
    Each rule below keys on something a healthy feed never does:

    * ``bozo`` — the parser reported a fault *and* we still took entries, so the
      item list is silently partial;
    * ``entries >= floor and usable == 0`` — the feed handed us a full page and
      not one item had a usable link/title/date, which is a format change; and
    * the feed's newest item being older than ``stale_days``.  Over the 18
      monitored sources the largest normal gap between publications was 5 days
      (p50 3, p95 5), so 14 sits about three times above the observed ceiling
      and fires on none of them today.
    """
    sources = health.get("sources") if isinstance(health, Mapping) else {}
    if not isinstance(sources, Mapping):
        return []
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    out = []
    for name, raw in sorted(sources.items()):
        if not isinstance(raw, Mapping):
            continue
        failures = _nonnegative_int(raw.get("consecutive_failures"))
        empties = _nonnegative_int(raw.get("consecutive_empty"))
        profile = str(raw.get("monitoring_profile") or "").strip()
        low_frequency = profile == LOW_FREQUENCY_PROFILE
        observation_id = str(raw.get("last_checked_at") or "")
        kind_label = "공식기관" if raw.get("kind") == "official" else "RSS/피드"

        # 부분 장애는 하드 실패와 별개로 본다 — 실패 중인 출처는 이미 위에서
        # 알리므로 중복 경보를 만들지 않되, 정상으로 보이는 출처의 조용한
        # 고장은 여기서만 잡힌다.
        if failures < failure_threshold:
            bozo = _nonnegative_int(raw.get("consecutive_bozo"))
            unusable = _nonnegative_int(raw.get("consecutive_unusable"))
            if bozo >= bozo_threshold:
                out.append(AlertSignal(
                    key=f"source:{name}:partial-parse", scope="source",
                    severity="warning", level=LEVEL_ATTENTION,
                    title=f"{name} 기사 목록 파일에 형식 오류가 있습니다",
                    detail=(f"{kind_label} 목록 파일이 연속 {bozo}회 깨진 채로 왔습니다. "
                            f"이번에 읽은 기사는 {_nonnegative_int(raw.get('last_usable'))}건"
                            "이고, 깨진 곳 뒤의 기사는 빠졌을 수 있습니다."),
                    impact="이 출처의 일부 기사가 빠질 수 있습니다. 다른 출처와 서비스는 정상입니다.",
                    action="반복되면 해당 사이트 형식이 바뀐 것입니다 — 수집 설정을 확인해 주세요.",
                    technical=(f"consecutive_bozo={bozo} "
                               f"usable={raw.get('last_usable')}/{raw.get('last_entries')} "
                               f"exception={raw.get('last_bozo_exception') or 'n/a'}"),
                    observation_id=observation_id, min_occurrences=1,
                ))
            elif unusable >= unusable_threshold:
                out.append(AlertSignal(
                    key=f"source:{name}:unusable", scope="source", severity="warning",
                    level=LEVEL_ATTENTION,
                    title=f"{name} 기사 목록을 읽지 못했습니다",
                    detail=(f"{kind_label} 목록은 받았는데 쓸 수 있는 기사가 하나도 "
                            f"없습니다. 연속 {unusable}회째로, 사이트 형식이 바뀌었을 "
                            "가능성이 큽니다."),
                    impact="이 출처의 기사가 수집되지 않습니다. 다른 출처와 서비스는 정상입니다.",
                    action="해당 사이트 형식이 바뀌었는지 확인해 주세요.",
                    technical=(f"consecutive_unusable={unusable} "
                               f"usable=0/{raw.get('last_entries')}"),
                    observation_id=observation_id, min_occurrences=1,
                ))
            quiet = _days_since(raw.get("last_newest_pub"), now)
            if not low_frequency and quiet is not None and quiet >= stale_days:
                out.append(AlertSignal(
                    key=f"source:{name}:stale", scope="source", severity="warning",
                    level=LEVEL_ATTENTION,
                    title=f"{name}에 새 기사가 {quiet}일째 없습니다",
                    detail=("수집 자체는 성공하고 있습니다. 그 사이트에 새 글이 "
                            "올라오지 않았거나, 새 글을 목록에서 못 찾고 있습니다."),
                    impact=IMPACT_NONE + " 이 출처의 새 기사만 없습니다.",
                    action="해당 사이트에 실제로 새 글이 있는지 한 번만 확인해 주세요.",
                    technical=(f"newest_pub={raw.get('last_newest_pub')} quiet_days={quiet} "
                               f"threshold={stale_days} observed_normal_gap_max=5"),
                    # 하루가 지나도 같은 '무소식'이다. 날짜가 아니라 **마지막 기사**를
                    # 지문으로 쓴다 — 새 글이 올라오면 알림 자체가 사라지고, 그때까지는
                    # 같은 사실을 매일 다시 말하지 않는다.
                    fingerprint=f"newest={raw.get('last_newest_pub')}",
                    observation_id=observation_id, min_occurrences=1,
                ))

        failure_started = (_parse_time(raw.get("failure_started_at")) or
                           _parse_time(raw.get("last_failure_at")))
        failure_age = now - failure_started if failure_started else timedelta(0)
        if failures >= failure_threshold and failure_age >= failure_alert_after:
            critical = failure_age >= failure_critical_after
            severity = "critical" if critical else "warning"
            hours = max(0, int(failure_age.total_seconds() // 3600))
            out.append(AlertSignal(
                key=f"source:{name}:failure", scope="source", severity=severity,
                # 이것은 자동으로 낫지 않는다 — 한 출처의 기사가 실제로 빠지고 있다.
                level=LEVEL_ACTION if severity == "critical" else LEVEL_ATTENTION,
                title=f"{name} 기사를 가져오지 못하고 있습니다",
                detail=f"{kind_label} 접속이 {hours}시간 동안 복구되지 않았습니다.",
                impact="이 출처의 기사만 브리핑·사이트에서 빠집니다. 다른 출처는 정상 수집됩니다.",
                action=("해당 사이트 또는 수집 경로를 확인해 주세요."
                        if critical else
                        "하루 이상 지속됐습니다. 해당 사이트가 열리는지 확인해 주세요."),
                technical=(f"consecutive_failures={failures} "
                           f"failure_hours={hours} "
                           f"last_error={raw.get('last_error') or 'n/a'}"),
                fingerprint=f"started={failure_started.isoformat() if failure_started else ''}",
                # 한 출처가 며칠 막힌 것은 할 일이지만 새벽에 깨울 일은 아니다 —
                # 다른 출처와 브리핑은 그대로 나간다. 아침 요약의 '할 일'로 간다.
                delivery=DELIVERY_DIGEST,
                observation_id=observation_id, min_occurrences=1,
            ))
        elif not low_frequency and empties >= empty_threshold:
            out.append(AlertSignal(
                key=f"source:{name}:empty", scope="source", severity="warning",
                level=LEVEL_ATTENTION,
                title=f"{name} 수집 결과가 계속 0건입니다",
                detail=(f"접속은 되는데 연속 {empties}회 기사가 하나도 없었습니다. "
                        "실제 무소식일 수도, 목록 형식이 바뀐 것일 수도 있습니다."),
                impact=IMPACT_NONE + " 이 출처의 새 기사만 없습니다.",
                action="해당 사이트에 새 글이 있는지 확인해 주세요.",
                technical=f"consecutive_empty={empties} last_count=0",
                observation_id=observation_id, min_occurrences=1,
            ))
    return out


def _sample_hashes(rows: object) -> set[str]:
    if not isinstance(rows, Iterable) or isinstance(rows, (str, bytes)):
        return set()
    return {str(row.get("hash"))[:12] for row in rows
            if isinstance(row, Mapping) and row.get("hash")}


def count_fingerprint(label: str, count: object) -> str:
    """건수가 흔들리는 알림의 지문. **자릿수**만 본다.

    자동 처리되는 품질 이벤트는 회차마다 건수가 조금씩 다르다(실측 2026-08-22
    하루: 2 · 4 · 5건). 건수를 그대로 지문에 넣으면 사실상 회차마다 다시 알리는
    것과 같아진다. 반대로 건수를 아예 빼면 2건이 500건이 돼도 조용하다.

    그래서 크기의 **자릿수**를 쓴다. 임계값을 새로 정하지 않으면서 "평소와 같은
    규모"와 "규모가 달라졌다"를 가른다. 심각도가 오르는 경우는 지문과 무관하게
    에스컬레이션이 이미 즉시 알린다.
    """
    try:
        value = max(0, int(count))
    except (TypeError, ValueError):
        value = 0
    return f"{label}~{len(str(value))}"


def _digest(values: Iterable[str]) -> str:
    """지문에 넣을 짧은 요약. **해시 목록을 그대로 이어 붙이면 안 된다** —
    지문은 200자에서 잘리므로, 잘린 뒤쪽에서 바뀐 항목이 조용히 묻힌다."""
    payload = "|".join(sorted(values))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def archive_quarantine_split(current: Mapping | None,
                             previous: Mapping | None) -> tuple[int, int]:
    """격리 건수를 **이번에 새로 생긴 것**과 **이전부터 유지되는 것**으로 나눈다.

    무결성 게이트는 매 빌드마다 아카이브 **전체**를 다시 훑는다
    (``build_data.apply_archive_integrity_gate``). 그래서 "격리 21건"은 오늘 21건이
    새로 생겼다는 뜻이 아니라 같은 21건이 계속 걸러지고 있다는 뜻인데, 알림은 그
    둘을 구분하지 못해 매번 새 사고처럼 보였다(실측 2026-08-20~22: 같은 21건에
    5회 통지).

    표본 해시는 20건까지만 남으므로 해시 비교만으로는 모자란다. 증가분과 표본에서
    새로 보인 해시 수 중 **큰 쪽**을 새로 생긴 것으로 본다 — 새 문제를 조용히
    넘기는 쪽으로는 틀리지 않는다.
    """
    total = _nonnegative_int((current or {}).get("quarantined"))
    if not isinstance(previous, Mapping):
        return total, 0
    before = _nonnegative_int(previous.get("quarantined"))
    fresh_hashes = _sample_hashes((current or {}).get("quarantine_samples"))
    old_hashes = _sample_hashes(previous.get("quarantine_samples"))
    # 앞 회차에 표본이 아예 없으면 해시 비교는 **전부 새것**이라고 말한다 —
    # 그건 비교가 아니라 정보 부재다. 그때는 건수 차이만 믿는다.
    by_hash = len(fresh_hashes - old_hashes) if old_hashes else 0
    new_count = max(total - before, by_hash)
    new_count = max(0, min(total, new_count))
    return new_count, total - new_count


SOURCE_UNAVAILABLE_CODE = "event_date_source_unavailable"


def _archive_event_date_sentence(archive_quality: Mapping, sanitized: int) -> str:
    """사이트에서 뺀 사건일을 **이유대로** 말한다.

    예전 문장은 "사건일이 잘못된 기사 N건은 날짜만 자동 정정했습니다"였다. 둘 다
    사실이 아니었다 — 고친 것이 아니라 표시하지 않은 것이고, 실측 2026-09-27
    1,412건은 전부 날짜가 틀려서가 아니라 원문 근거(본문)를 다시 확인할 수 없어서였다.
    사유별 건수(`sanitize_codes`)가 없는 옛 기록은 두 경우를 함께 부른다.
    """
    codes = archive_quality.get("sanitize_codes")
    if not isinstance(codes, Mapping) or not codes:
        return (f"원문 근거를 다시 확인할 수 없거나 날짜가 비정상인 사건일 "
                f"{sanitized}건은 사이트에 표시하지 않았습니다.")
    unavailable = min(sanitized, _nonnegative_int(codes.get(SOURCE_UNAVAILABLE_CODE)))
    return (f"사건일 {sanitized}건은 사이트에 표시하지 않았습니다 — 원문 근거를 "
            f"다시 확인할 수 없음 {unavailable}건 · 날짜 이상 {sanitized - unavailable}건.")


def _codes_summary(codes: object) -> str:
    if not isinstance(codes, Mapping) or not codes:
        return "-"
    return ",".join(f"{str(code).removeprefix('event_date_')}:{_nonnegative_int(count)}"
                    for code, count in sorted(codes.items()))


def data_gate_signals(record: Mapping | None,
                      previous: Mapping | None = None) -> list[AlertSignal]:
    """Translate one ``data_quality_gate`` record into actionable signals.

    ``previous`` is the preceding gate record when one exists.  It only tells a
    *new* problem from one that is already known and still handled
    automatically; judgement thresholds stay in the modules that own them.
    """
    if not isinstance(record, Mapping):
        return []
    observation_id = str(record.get("observation_id") or
                         record.get("generated_at") or record.get("date") or "")
    out = []
    archive_quality = record.get("archive_quality")
    archive_quality = archive_quality if isinstance(archive_quality, Mapping) else {}
    quarantined = _nonnegative_int(archive_quality.get("quarantined"))
    sanitized = _nonnegative_int(archive_quality.get("sanitized"))
    if quarantined or sanitized:
        previous_archive = (previous.get("archive_quality")
                            if isinstance(previous, Mapping) else None)
        previous_archive = (previous_archive
                            if isinstance(previous_archive, Mapping) else None)
        new_quarantine, kept_quarantine = archive_quarantine_split(
            archive_quality, previous_archive)
        samples = (list(archive_quality.get("quarantine_samples") or []) +
                   list(archive_quality.get("sanitize_samples") or []))
        hashes = ", ".join(sorted(_sample_hashes(samples))[:5])
        date_sentence = _archive_event_date_sentence(archive_quality, sanitized)
        if quarantined:
            title = "신뢰하기 어려운 아카이브 기사를 자동 제외했습니다"
            counted = (f"제외 {quarantined}건" if previous_archive is None else
                       f"새로 제외 {new_quarantine}건 · 기존 제외 유지 {kept_quarantine}건")
            detail = f"원문과 내용이 다른 기사를 사이트 출력에서 뺐습니다 — {counted}."
            if sanitized:
                detail += " " + date_sentence
        else:
            title = "확인할 수 없는 아카이브 사건일을 표시하지 않았습니다"
            detail = date_sentence + " 기사 내용은 그대로 내보냈습니다."
        out.append(AlertSignal(
            # 격리와 정제는 같은 무결성 사고의 강도 차이다. 키를 하나로
            # 유지하면 정제 경고 뒤 격리가 생겼을 때 severity escalation은
            # 즉시 알리면서, 워크플로 재시도는 같은 사고로 중복 발송하지 않는다.
            key="quality:archive-integrity", scope="data_gate",
            severity="critical" if quarantined else "warning",
            # 사고가 아니라 **품질 관리가 제대로 돈 결과**다. severity 는 내부
            # 에스컬레이션 계약이라 그대로 두고, 운영자에게 보이는 등급만 나눈다.
            level=LEVEL_ATTENTION,
            title=title, detail=detail,
            impact="없음 — 제외된 기사만 사이트에서 빠지고, 나머지 뉴스와 서비스는 정상입니다.",
            action=ACTION_NONE + " 매 빌드에서 다시 검사합니다.",
            technical=(f"checked={_nonnegative_int(archive_quality.get('checked'))} "
                       f"quarantined={quarantined} sanitized={sanitized} "
                       f"sanitize_codes={_codes_summary(archive_quality.get('sanitize_codes'))} "
                       f"samples={hashes or 'see build log'}"),
            # **정제 건수는 지문에 넣지 않는다.** 아카이브가 커지면 날짜 정정은
            # 매일 늘어난다(실측 6→40→72→100→142). 그것까지 지문에 넣으면 새로
            # 생긴 것이 없는 날에도 같은 알림이 매일 다시 나간다.
            fingerprint=(f"q={quarantined}:"
                         + _digest(_sample_hashes(
                             archive_quality.get("quarantine_samples")))),
            # 지문은 목록이 **줄어도** 바뀐다. 제외가 풀린 날(실측 2026-09-27: 36→35,
            # 새로 제외 0건)에 "자동 제외했습니다"를 다시 보낼 이유가 없다. 새로
            # 제외된 기사가 있을 때만 되풀이한다 — 격리가 처음 생기는 것은
            # 심각도 상승으로, 해결 뒤 재발은 재발로 여전히 즉시 알린다.
            renotify=previous_archive is None or new_quarantine > 0,
            observation_id=observation_id, min_occurrences=1,
        ))
    tracking = record.get("tracking")
    if isinstance(tracking, Mapping) and tracking.get("applicable") and tracking.get("below_target"):
        out.append(AlertSignal(
            key="quality:tracking-rate", scope="data_gate", level=LEVEL_ATTENTION,
            title="이슈 추적률이 기준을 밑돕니다",
            detail=("같은 이슈로 이어 붙는 기사 비율이 목표보다 낮습니다. "
                    "뉴스가 한산한 기간에도 나타나는 값입니다."),
            impact=IMPACT_NONE + " 사이트의 이슈 묶음이 평소보다 잘게 나뉠 수 있습니다.",
            action=ACTION_WATCH,
            technical=(f"rate={tracking.get('rate')} target={tracking.get('target')} "
                       f"window_briefings={tracking.get('window_briefings')}"),
            # 값은 회차마다 흔들리지만 '기준 미달'이라는 사실은 그대로다.
            fingerprint="below-target",
            observation_id=observation_id, min_occurrences=2,
        ))

    # 이슈 병합 후보 감시. 판정은 issue_candidate_stats.guardrails 가 이미 했고
    # 여기서는 **전달만** 한다 — 임계값이 두 곳에 있으면 반드시 어긋난다.
    #
    # 부르는 속도를 심각도로 가른다 — 이 기록은 **하루 한 번**만 생긴다
    # (data_gate_metrics 는 daily-brief 에서만 돈다). 그래서 min_occurrences=2 는
    # '내일 다시 보고'가 아니라 **이틀 뒤**라는 뜻이다.
    #
    #   warning  — 아직 잃은 것은 없고 여유가 줄었다는 신호다. 하루치 후보 분포는
    #              그날 수집량을 따라 흔들리므로 한 회차만 보고 부르면 한산한 날마다
    #              울린다(추적률 게이트에서 이미 치른 대가다). 이틀 연속일 때 부른다.
    #   critical — 계획한 컷이 **지금 실제로 병합을 놓치고 있다**. 표본 하한(50건)과
    #              비율 판정을 이미 통과한 값이라 그날 수집량 문제가 아니다.
    #              하루를 더 기다리면 그 하루치 병합을 그냥 잃는다.
    #
    # 같은 원리가 quality:curation-failure 에 이미 있다(유실 10건 이상이면 즉시).
    #
    # 문구만 여기서 감싼다. guardrails 의 제목·상세는 컷 값과 보존율로 쓰인
    # **개발자 문장**이라("컷을 올려야 한다") 운영자가 그것으로 할 수 있는 일이
    # 없다. 조치할 수 없는 알림이 섞이면 결국 전체가 안 읽힌다.
    candidates = record.get("issue_candidates")
    if isinstance(candidates, Mapping) and candidates.get("applicable"):
        for guard in candidates.get("guards") or []:
            if not isinstance(guard, Mapping):
                continue
            key = str(guard.get("id") or "").strip()
            if not key:
                continue
            severity = str(guard.get("severity") or "warning")
            out.append(AlertSignal(
                key=key, scope="data_gate", severity=severity, level=LEVEL_ATTENTION,
                title="이슈 묶음 정확도 점검 항목이 있습니다",
                detail=str(guard.get("title") or "이슈 병합 후보 감시"),
                impact=IMPACT_NONE + " 이슈를 묶는 정확도만 영향을 받습니다.",
                action=("개발자 확인이 필요합니다 — 서비스 중단은 아닙니다."
                        if severity == "critical" else
                        "운영 조치는 필요 없습니다 — 개발자 확인 항목입니다."),
                technical=f"[{key}] {guard.get('detail') or ''}",
                # 보존율·컷 여유는 회차마다 소수점이 움직인다. 같은 항목이 같은
                # 심각도로 계속 걸려 있는 것은 새 소식이 아니다.
                fingerprint=f"guard:{severity}",
                observation_id=observation_id,
                min_occurrences=1 if severity == "critical" else 2,
            ))

    weeks = record.get("topic_weeks")
    if isinstance(weeks, Mapping):
        hidden = []
        # A missing ratio means there is not enough data to judge; it is not an
        # operational defect and should not page an administrator.
        if weeks.get("flow_ratio") is not None and not weeks.get("flow_visible", True):
            hidden.append("주제 흐름 표")
        if weeks.get("slope_ratio") is not None and not weeks.get("slope_visible", True):
            hidden.append("슬로프 그래프")
        if hidden:
            out.append(AlertSignal(
                key="quality:topic-weeks", scope="data_gate", level=LEVEL_ATTENTION,
                title="신뢰하기 어려운 추세 지표를 자동으로 숨겼습니다",
                detail=(f"주별 수집량 차이가 커서 {' · '.join(hidden)}를 화면에서 "
                        "자동으로 내렸습니다. 잘못된 추세를 보여 주지 않으려는 "
                        "안전장치가 작동한 것입니다."),
                impact=IMPACT_NONE + " 사이트의 다른 화면은 그대로 보입니다.",
                action="필요 없음 — 주별 수집량이 고르게 쌓이면 자동으로 다시 표시됩니다.",
                technical=(f"flow_ratio={weeks.get('flow_ratio')} "
                           f"slope_ratio={weeks.get('slope_ratio')} "
                           f"threshold={weeks.get('limit')} totals={weeks.get('totals')}"),
                # 비율은 매일 조금씩 움직인다(실측 2.5098→2.549→2.8163→2.5536). 그
                # 숫자를 지문에 넣으면 **숨은 지표가 그대로인데도** 매일 다시 알린다.
                # 실제로 달라지는 것은 '무엇이 숨었나' 뿐이다.
                fingerprint="hidden=" + ",".join(hidden),
                observation_id=observation_id, min_occurrences=2,
            ))
    return out


# 실패한 step 하나가 서비스에 무엇을 하는지는 step 마다 다르다. 셋을 한 문장으로
# 묶으면("웹 품질 파이프라인 실행 실패") 운영자는 사이트가 멈춘 것인지 지표만
# 빈 것인지 알 수 없다 — 그 판단이 이 알림의 존재 이유다.
_WEB_PIPELINE_LABELS = {
    "web_build": "웹 데이터 빌드",
    "data_gate": "데이터 품질 기록",
    "web_deploy": "Cloudflare 배포·스모크",
}
_WEB_PIPELINE_STAGES = {
    "web_build": {
        "title": "사이트에 올릴 데이터를 만들지 못했습니다",
        "impact": ("사이트가 이전 데이터 그대로 남습니다. 텔레그램 브리핑 발송은 "
                   "영향받지 않습니다."),
        "action": "워크플로 로그를 확인해 주세요. 다음 예약 실행에서 자동 재시도합니다.",
        "serving": True,
    },
    "web_deploy": {
        "title": "사이트 배포가 실패했습니다",
        "impact": ("새 데이터가 사이트에 반영되지 않았습니다. 텔레그램 브리핑은 "
                   "정상 발송됩니다."),
        "action": "배포 로그와 사이트 접속을 확인해 주세요.",
        "serving": True,
    },
    "data_gate": {
        "title": "오늘치 품질 기록을 남기지 못했습니다",
        "impact": "없음 — 수집·발송·사이트는 정상입니다. 품질 지표만 오늘치가 비어 있습니다.",
        "action": ACTION_WATCH,
        "serving": False,
    },
}


# 물어본 적 없는 단계는 실패가 아니다.
#
# `data_gate` 는 `data_gate_metrics.py` 를 부르는 **daily-brief 전용** 스텝이다.
# crawl.yml 에는 그 스텝 자체가 없어 `--data-gate-outcome` 을 넘기지 않는데,
# 안 넘어온 값이 `missing` 으로 채워지고 `!= "success"` 에 걸렸다. 그래서 크롤이
# 보내는 웹 알림에는 실재하지 않는 단계가 매번 실패로 끼어 있었다 — 실측
# 2026-09-04 run 33833880969: 배포가 잡 제한에 잘린 진짜 원인 옆에
# `데이터 품질 기록=missing` 이 나란히 붙어 나갔다.
#
# 그 문구는 두 번 해롭다. 없는 단계를 찾아보게 만들고, 진짜 원인 하나를 둘로
# 흐린다 — 이 모듈이 세 단계를 굳이 따로 부르는 이유가 그 반대였다.
#
# 반대로 `web_build`·`web_deploy` 는 **필수**다. 그 값이 안 넘어오면 그것 자체가
# 배선 사고이고, 조용해지는 쪽이 훨씬 나쁘다 — 이 알림이 생긴 이유가 웹이
# 깨졌는데 알림이 0건이던 2026-09-01 회차다.
_WEB_PIPELINE_OPTIONAL_STAGES = frozenset({"data_gate"})
# `skipped` 는 조건이 걸러 냈다는 뜻이고 `missing` 은 물어본 적이 없다는 뜻이다.
# 선택 단계에서는 둘 다 '이 회차엔 해당 없음'이다 (tools/failure_domains.py 와
# 같은 구분을 쓴다).
_WEB_PIPELINE_NOT_RUN = frozenset({"skipped", "missing"})


def _stage_failed(stage: str, normalized: Mapping[str, str]) -> bool:
    outcome = normalized[stage]
    if outcome == "success":
        return False
    if stage in _WEB_PIPELINE_OPTIONAL_STAGES and outcome in _WEB_PIPELINE_NOT_RUN:
        return False
    return True


def web_pipeline_signals(outcomes: Mapping | None, *,
                         observation_id: str = "") -> list[AlertSignal]:
    """Translate explicit GitHub step outcomes into one pipeline incident.

    This path deliberately does not depend on ``delivery_log.jsonl``: a failed
    build or metrics step may be unable to create that log record at all.  The
    stable key keeps retries idempotent, while ``observation_id`` (normally the
    GitHub run id) lets a genuinely new failed run count as a new observation.
    """
    if not isinstance(outcomes, Mapping):
        return []
    normalized = {
        stage: str(outcomes.get(stage) or "missing").strip().lower()
        for stage in _WEB_PIPELINE_LABELS
    }

    failed: list[str] = []
    # Downstream steps are expected to be skipped after a build failure, so
    # report the root failure instead of paging three times for one incident.
    if _stage_failed("web_build", normalized):
        failed.append("web_build")
    else:
        if _stage_failed("data_gate", normalized):
            failed.append("data_gate")
        if _stage_failed("web_deploy", normalized):
            failed.append("web_deploy")
    if not failed:
        return []

    # 제목·영향은 **서비스에 닿는** step 을 먼저 말한다. 지표 기록만 실패한 날에
    # "배포 실패"라고 부르면 다음에 진짜 배포가 죽었을 때 안 읽힌다.
    lead = next((stage for stage in ("web_build", "web_deploy", "data_gate")
                 if stage in failed), failed[0])
    spec = _WEB_PIPELINE_STAGES[lead]
    serving = any(_WEB_PIPELINE_STAGES[stage]["serving"] for stage in failed)
    detail = " · ".join(
        f"{_WEB_PIPELINE_LABELS[stage]}={normalized[stage]}" for stage in failed)
    return [AlertSignal(
        key="quality:web-pipeline-failure", scope="web_pipeline",
        severity="critical" if serving else "warning",
        level=LEVEL_ACTION if serving else LEVEL_ATTENTION,
        title=spec["title"],
        detail=("자동 실행이 도중에 멈췄습니다."
                if serving else "자동 실행 중 한 단계가 끝나지 못했습니다."),
        impact=spec["impact"],
        action=spec["action"],
        # data_quality_gate 안내는 **그 단계가 실제로 실패한 회차에만** 붙인다.
        # 늘 붙이면 그 기록이 아예 없는 crawl 알림에까지 따라와, 운영자가 없는
        # 파일을 찾게 된다.
        technical=(f"{detail}. "
                   + ("data_quality_gate 기록이 없을 수 있으므로 "
                      if "data_gate" in failed else "")
                   + "워크플로 로그와 배포 상태를 확인해 주세요."),
        # 한 번의 실패는 3시간 뒤 다음 실행이 다시 만든다. 두 번 연속이면 저절로
        # 풀리지 않는 것이라 그때 바로 부른다. 한 번만 난 것은 아침 요약에 남는다.
        observation_id=str(observation_id).strip(), min_occurrences=2 if serving else 1,
    )]


# 빌드가 **끝까지 돌았는데** 결과가 온전하지 않은 상태다. 실패도 정상도 아니다.
#
# `web/build_data.py` 는 서로 다른 두 클러스터가 같은 issue_id 를 들고 나오면
# (실측 2026-09-01: 팰리세이즈 vs 자포리자) 국소 건수에 한해 기사 해시 기반
# fallback ID 로 갈라 놓고 빌드를 계속한다 — 그 결과가 `build_mode=degraded` 다.
# 사이트는 서고 브리핑도 나가지만 그 이슈들은 검토를 못 받은 카드로 떠 있다.
#
# 이 신호가 없으면 degraded 는 워크플로 어디에도 안 나타난다. meta.json/status.json
# 안에만 있고 그 파일을 여는 사람은 없다 — 즉 `ok` 와 구별되지 않는다. 그래서
# **격리 건수를 지문으로** 둔다: 같은 오염이 이어지는 동안은 3시간마다 다시
# 울리지 않고, 건수가 움직일 때만 다시 알린다.
_BUILD_MODE_DEGRADED = "degraded"


def web_identity_signals(build_mode: str | None, *, quarantined_count: int = 0,
                         observation_id: str = "") -> list[AlertSignal]:
    """Surface a build that completed with quarantined identities.

    A degraded build is not a failure: the deploy proceeds and the briefing is
    unaffected.  It is also not ``ok``: some clusters are shown under a fallback
    ID that no reviewer has confirmed.  Reporting it as either one loses the
    distinction the identity architecture exists to make.
    """
    if build_mode is None:
        return []
    normalized = str(build_mode).strip().lower()
    if normalized != _BUILD_MODE_DEGRADED:
        return []
    count = max(0, int(quarantined_count or 0))
    return [AlertSignal(
        key="quality:web-identity-degraded", scope="web_identity",
        severity="warning", level=LEVEL_ATTENTION,
        title="같은 ID 를 쓰던 이슈를 자동으로 갈라 놓았습니다",
        detail=(f"서로 다른 사건 {count}건이 같은 이슈 ID 를 물고 있어 "
                "기사별 임시 ID 로 분리했습니다. 잘못 합쳐진 이슈를 그대로 "
                "내보내지 않으려는 안전장치가 작동한 것입니다."),
        impact=("사이트와 브리핑은 정상입니다. 해당 이슈만 이어짐 기록 없이 "
                "새 카드로 떠 있습니다."),
        action=("필요 없음 — 원인이 사라지면 자동으로 원래 ID 로 돌아옵니다. "
                "같은 건수가 계속 남으면 확인해 주세요."),
        technical=(f"build_mode=degraded quarantined_cluster_count={count}. "
                   "meta.json/status.json 의 identity.events 에 legacy_issue_id 가 있습니다."),
        # 오염이 이어지는 동안 건수는 그대로다. 그 상태가 새 소식은 아니다 —
        # 건수가 움직일 때만 다시 말한다.
        fingerprint=f"quarantined={count}",
        observation_id=str(observation_id).strip(), min_occurrences=1,
    )]


# 주간 판세가 금요일 저녁까지 안 나갔는가.
#
# 이 판정은 **Weekly 워크플로 밖에서** 해야 한다. 2026-09-18 deploy-web.yml 의
# 권한 한 줄이 어긋났을 때 Weekly 는 열한 번 연속 startup_failure 로 죽었는데,
# 그 죽음은 잡이 뜨기 전이라 워크플로 안의 어떤 스텝도, `if: always()` 도 돌지
# 않았다. 자기가 죽은 것을 스스로 알릴 수 있는 워크플로는 없다. 그래서 3시간마다
# 도는 crawl 이 대신 본다.
#
# 창을 금요일 21:00 KST 에 여는 이유: 실측 배달 시각은 18:58·19:06·20:31 이었다
# (전부 crawl 복구 경로). 21시면 정상 복구가 이미 한두 번 지나간 뒤다. 한 번은
# 토요일 00:01 에 나갔는데, 그 주는 알림이 떴어야 맞다 — 7시간 늦은 것이다.
# 창을 일요일 12:00 KST 에 닫는 것은 게이트의 복구 창과 같다.
WEEKLY_DEADLINE_HOUR = 21
WEEKLY_SCOPE = "weekly_delivery"


def weekly_delivery_window(now: datetime | None = None) -> bool:
    """금요일 21:00 ~ 일요일 12:00 KST. 이 밖에서는 아예 판정하지 않는다."""
    local = _utc_now(now).astimezone(KST)
    weekday = local.weekday()  # Monday=0
    return ((weekday == 4 and local.hour >= WEEKLY_DEADLINE_HOUR)
            or weekday == 5
            or (weekday == 6 and local.hour < 12))


def weekly_delivery_signals(snapshot: Mapping | None, *, now: datetime | None = None,
                            observation_id: str = "") -> tuple[list[AlertSignal], set[str]]:
    """주간 판세 미발송 신호와, 이번 회차가 그 scope 를 판정했는지.

    창 밖이면 scope 를 비워 돌려준다 — 판정하지 않은 것과 '이상 없음'은 다르다.
    빈 scope 는 앞선 사건을 해소하지도, 새로 만들지도 않는다.
    """
    if not isinstance(snapshot, Mapping) or not weekly_delivery_window(now):
        return [], set()
    if snapshot.get("complete"):
        return [], {WEEKLY_SCOPE}

    week = str(snapshot.get("week_id") or "이번 주")
    dm = str(snapshot.get("dm") or "missing")
    channel = str(snapshot.get("channel") or "missing")
    # 운영자 문장에는 상태 코드가 새면 안 된다(tests/test_operator_alert_contract.py).
    # 사람 말로 어디까지 갔는지만 적고, 코드는 technical 로 내린다.
    reached = "받는 분께 전달된 기록이 없습니다" if dm != "sent" else (
        "개인 알림은 나갔지만 구독 채널 공개가 확인되지 않았습니다")
    return [AlertSignal(
        key=f"weekly:delivery-missing:{week}", scope=WEEKLY_SCOPE,
        severity="critical", level=LEVEL_ACTION, min_occurrences=1,
        title="금요일 주간 판세가 발송되지 않았습니다",
        detail=f"{week} 주간 판세가 금요일 밤까지 {reached}",
        impact=("이번 주 주간 판세를 받지 못합니다. 매일 아침 브리핑과 사이트는 "
                "그대로 정상입니다."),
        action=("GitHub 의 Weekly report 워크플로를 확인해 주세요. 일요일 낮까지는 "
                "수집이 끝날 때마다 자동으로 다시 시도합니다."),
        # 마지막 줄에만 값이 나온다 — 나머지 넷은 사람 말이다.
        technical=(f"{week} 개인알림={dm} 채널={channel}. "
                   "Weekly report 워크플로 로그를 확인해 주세요."),
        observation_id=str(observation_id).strip(),
    )], {WEEKLY_SCOPE}


def collection_pipeline_signals(outcome: str | None, *,
                                observation_id: str = "") -> list[AlertSignal]:
    """Expose a collector crash even when no new source snapshot was written."""
    if outcome is None or str(outcome).strip().lower() == "success":
        return []
    normalized = str(outcome).strip().lower() or "missing"
    return [AlertSignal(
        key="source:collection-pipeline-failure", scope="collection_pipeline",
        severity="critical", level=LEVEL_ACTION,
        title="뉴스 수집 작업이 끝까지 실행되지 못했습니다",
        detail="이번 회차 수집이 도중에 멈췄습니다.",
        impact=("이번 회차에 들어왔어야 할 새 기사가 빠집니다. 이미 발행된 브리핑과 "
                "사이트는 그대로 유지됩니다."),
        action="워크플로 로그를 확인해 주세요. 다음 예약 회차에 자동으로 다시 수집합니다.",
        technical=(f"news_bot step outcome={normalized}. source_yield가 갱신되지 않았을 수 있어 "
                   "이전 수집 상태를 정상 관측으로 사용하지 않습니다."),
        # 한 번 멈춘 수집은 3시간 뒤 다음 회차가 다시 모은다. 두 번 연속이면 부른다.
        observation_id=str(observation_id).strip(), min_occurrences=2,
    )]


SAFETY_RUN_FRESH = timedelta(minutes=90)
SAFETY_FEED_SILENT = timedelta(days=3)


def safety_lane_signals(state: Mapping | None, *, now: datetime,
                        observation_id: str = "") -> list[AlertSignal]:
    """「안전 → 산업·원자력안전」 수집이 멈췄는지 본다. 크롤이 끝난 직후에만 부른다.

    ① 방금 끝난 회차가 상태 파일에 없거나, 판정할 기사가 있었는데 하나도 판정하지 못했다 →
       두 번 연속이면 즉시. 레인 예외는 크롤을 멈추지 않으므로 수집 신호로는 안 보인다.
    ② 수집처 하나가 3일째 기사 0건 → 하루 요약. 다른 수집처가 돌고 있으면 화면은 멀쩡하다.
    """
    state = state if isinstance(state, Mapping) else {}
    runs = [row for row in state.get("runs") or [] if isinstance(row, Mapping)]
    last = runs[-1] if runs else {}
    ran_at = _parse_time(last.get("at"))
    signals: list[AlertSignal] = []
    missing = ran_at is None or now - ran_at > SAFETY_RUN_FRESH
    stuck = not missing and int(last.get("failed") or 0) > 0 and not int(last.get("judged") or 0)
    if missing or stuck:
        signals.append(AlertSignal(
            key="safety:lane-stopped", scope="safety_lane", severity="critical", level=LEVEL_ACTION,
            delivery=DELIVERY_IMMEDIATE,
            title="안전 탭 수집이 두 번 연속 멈췄습니다",
            detail=("새 기사를 모으지 못했습니다." if missing else "기사는 모았지만 분류하지 못했습니다."),
            impact="안전 탭에 새 소식이 올라오지 않습니다. 다른 화면과 아침 브리핑은 그대로입니다.",
            action="워크플로 로그의 [안전 레인] 줄을 확인해 주세요. 놓친 기사는 복구되면 자동으로 이어서 분류합니다.",
            technical=f"safety_state.runs[-1].at={last.get('at')!r} judged={last.get('judged')} failed={last.get('failed')}",
            observation_id=str(observation_id).strip(), min_occurrences=2,
        ))
    silent = sorted(name for name, at in (state.get("feeds_seen") or {}).items()
                    if (seen := _parse_time(at)) is not None and now - seen >= SAFETY_FEED_SILENT)
    if silent and not missing:
        shown = ", ".join(silent[:4]) + (f" 외 {len(silent) - 4}곳" if len(silent) > 4 else "")
        signals.append(AlertSignal(
            key="safety:feeds-silent", scope="safety_lane", severity="warning", level=LEVEL_ATTENTION,
            delivery=DELIVERY_DIGEST,
            title=f"안전 탭 수집처 {len(silent)}곳에서 3일째 기사가 없습니다",
            detail=f"{shown}.",
            impact="그 수집처의 기사가 빠질 수 있습니다. 나머지 수집처는 돌고 있습니다.",
            action="며칠 더 이어지면 개발자에게 알려 주세요. 주소가 바뀌었을 수 있습니다.",
            technical="; ".join(f"{name}={state['feeds_seen'][name]}" for name in silent)[:600],
            observation_id=str(observation_id).strip(), min_occurrences=1,
            fingerprint="|".join(silent),
        ))
    return signals


# 오디오 스텝이 워크플로 출력으로 넘기는 판정. `success` 도 `failure` 도 아닌
# 세 번째 값이 있어야 하는 이유는 복구 방법이 정반대이기 때문이다 — 생성 실패는
# 다시 만들어야 하고, 전달 실패는 **절대 다시 만들면 안 되고** 이미 만든 파일을
# 다시 올리기만 해야 한다(2026-09-10 실사고).
AUDIO_OUTCOME_DELIVERY_FAILED = "delivery_failed"


def _audio_labeled(fast_outcome: str | None, expert_outcome: str | None):
    return (("빠른", fast_outcome), ("전문가", expert_outcome))


def audio_pipeline_signals(fast_outcome: str | None, expert_outcome: str | None, *,
                           observation_id: str = "") -> list[AlertSignal]:
    """오디오 브리핑이 그날 빠졌다는 사실을 관측 가능하게 만든다.

    2026-09-08 까지 이 신호는 없었다. 오디오 스텝은 `python audio_brief.py || echo`
    라 스크립트가 실패해도 스텝 outcome 이 항상 success 였고, 알림 스텝은 애초에
    오디오 outcome 을 받지도 않았다. 두 겹으로 가려져서 이틀 연속(09-07 일일 한도,
    09-08 TTS 503) 오디오가 통째로 빠졌는데도 GitHub UI 는 ✓ 였고, 사용자가
    "왜 안 왔지" 하고 물어야 알았다.

    **두 가지 실패를 가른다.** 2026-09-10 에는 전문가 음원이 정상으로 만들어졌는데
    (774초·12.1MB) 텔레그램 업로드가 write timeout 으로 죽었다. 생성은 성공했으므로
    스텝은 `expert=success` 를 넘겼고 이 함수는 아무 말도 하지 않았다 — 구독 채널에
    전문가 오디오가 통째로 빠진 날인데도. 생성 실패와 전달 실패는 사용자에게
    보이는 결과가 같아도 **고치는 방법이 정반대**라 한 신호로 뭉치면 안 된다.

    LEVEL_ACTION 이 아니라 ATTENTION 인 이유: 오디오는 부가 기능이라 텍스트
    브리핑·사이트는 정상으로 나간다. 그래도 침묵보다는 낫다 — 이 알림의 목적은
    복구 재실행을 **사람이 판단할 수 있게** 하는 것이다.

    min_occurrences=1: 하루 한 번뿐인 산출물이라 "두 번 연속"을 기다리면 이틀을
    잃는다. 오늘 빠졌으면 오늘 말해야 한다.
    """
    def normalized(outcome: str | None) -> str:
        return str(outcome).strip().lower() if outcome is not None else ""

    def undelivered(outcome: str | None) -> bool:
        return normalized(outcome) == AUDIO_OUTCOME_DELIVERY_FAILED

    def failed(outcome: str | None) -> bool:
        return (outcome is not None and normalized(outcome) != "success"
                and not undelivered(outcome))

    missing = [label for label, outcome in _audio_labeled(fast_outcome, expert_outcome)
               if failed(outcome)]
    stuck = [label for label, outcome in _audio_labeled(fast_outcome, expert_outcome)
             if undelivered(outcome)]
    signals: list[AlertSignal] = []
    observation = str(observation_id).strip()
    technical_tail = (f"audio_brief={fast_outcome or 'missing'} / "
                      f"expert_audio_brief={expert_outcome or 'missing'}.")

    if missing:
        both = len(missing) == 2
        names = "·".join(missing)
        # 만들어지기는 한 쪽. 전달만 실패한 변형도 여기 든다 — 웹 매니페스트
        # 날짜를 오늘로 올리는 것은 **생성**이지 발송이 아니다.
        generated = [label for label, outcome in
                     _audio_labeled(fast_outcome, expert_outcome)
                     if outcome is not None and not failed(outcome)]
        # 한쪽만 실패한 날의 영향은 정반대다. 성공한 쪽이 웹 매니페스트의 날짜를
        # 오늘로 올리는데(audio_brief._write_audio_variant), 날짜가 바뀌면 전날
        # variant 메타를 통째로 버린다 — 실패한 쪽은 **지난 날짜 음성까지 함께**
        # 목록에서 사라진다. 09-08 실측: 빠른이 성공하자 09-06 전문가 항목이 같이
        # 지워져 사이트에 전문가 브리핑이 하나도 남지 않았다. 여기에 "직전 음성이
        # 남는다"고 쓰면 운영자가 영향을 정반대로 판단한다.
        if generated:
            impact = (f"텍스트 브리핑과 사이트는 정상입니다. 다만 오늘 만들어진 "
                      f"{'·'.join(generated)} 브리핑이 웹 플레이어를 오늘 날짜로 넘기면서, "
                      f"{names} 브리핑은 지난 날짜 음성까지 목록에서 사라집니다 — "
                      f"지금 사이트에 {names} 브리핑이 하나도 없습니다.")
        else:
            impact = ("텍스트 브리핑과 사이트는 정상입니다. 오디오만 빠지며, 웹 "
                      "플레이어에는 직전에 성공한 날짜의 음성이 그대로 남습니다.")
        signals.append(AlertSignal(
            key="quality:audio-brief-missing", scope="audio_pipeline",
            severity="critical" if both else "warning", level=LEVEL_ATTENTION,
            title=f"{names} 오디오 브리핑이 생성되지 않았습니다",
            detail=f"오늘 {names} 브리핑 음성이 만들어지지 않아 구독 채널에 나가지 않았습니다.",
            impact=impact,
            action=("복구하려면 아침 브리핑 워크플로를 '빠진 오디오 재발송' 옵션으로 다시 "
                    "실행해 주세요. 음성 생성 서버가 일시적으로 붐빈 경우라면 시간을 두고 "
                    "실행하면 대개 풀립니다."),
            technical=(f"{technical_tail} "
                       "복구는 daily-brief workflow_dispatch 의 audio_recovery=true "
                       "(force_audio 는 --no-send 라 발송되지 않는다). 실패 사유는 "
                       "워크플로 로그의 '[audio]'·'[expert-audio]' 줄."),
            observation_id=observation, min_occurrences=1,
        ))

    if stuck:
        names = "·".join(stuck)
        signals.append(AlertSignal(
            key="quality:audio-brief-undelivered", scope="audio_pipeline",
            severity="critical" if len(stuck) == 2 else "warning",
            level=LEVEL_ATTENTION,
            title=f"{names} 오디오가 텔레그램으로 전달되지 않았습니다",
            detail=(f"{names} 브리핑 음성은 정상적으로 만들어졌지만 텔레그램 전송이 "
                    f"끝나지 않아 구독 채널에 나가지 않았습니다."),
            impact=("텍스트 브리핑과 사이트, 웹 플레이어는 정상입니다. 만들어진 음원은 "
                    "그대로 보존되어 있어, 복구 실행은 음성을 다시 만들지 않고 전송만 "
                    "다시 시도합니다."),
            action=("복구하려면 아침 브리핑 워크플로를 '빠진 오디오 재발송' 옵션으로 다시 "
                    "실행해 주세요. 이미 만들어 둔 음원을 그대로 다시 올리므로 음성 생성 "
                    "비용은 들지 않습니다."),
            technical=(f"{technical_tail} 생성 성공·전달 미완료는 오디오 스크립트 종료 "
                       "코드 3 이다. 사유는 web/public/data/audio/audio.json 의 "
                       "variants[].delivery.state (telegram_failed / no_file_id / "
                       "queue_failed) 와 워크플로 로그의 '[audio] 텔레그램' 줄. "
                       "복구는 audio_recovery=true → `--recover` (TTS 재호출 없음)."),
            observation_id=observation, min_occurrences=1,
        ))
    return signals


# 렌더 스모크가 판정을 낸 outcome. `skipped`·`cancelled` 는 판정이 없었던 회차라
# 신호도 해소도 만들지 않는다 — 안 돈 검사가 앞선 실패를 '정상'으로 덮으면 안 된다.
RENDER_SMOKE_JUDGED = frozenset({"success", "failure"})


def render_smoke_signals(outcome: str | None, *,
                         observation_id: str = "") -> list[AlertSignal]:
    """배포 뒤 실제 브라우저로 연 사이트가 제대로 그려졌는가.

    2026-09-19 부터 11-21 까지 이 검사는 **매일** 실패했는데 아무도 몰랐다.
    스텝이 continue-on-error 이고, tools/failure_domains.py 는 브리핑이 나간
    날이면 web=failure 여도 잡을 초록으로 둔다 — 실패는 아무도 안 여는 로그
    주석에만 남았다. 실패 원인은 검사 자신의 타이밍 문제였지만(render_smoke.mjs
    주석), 같은 자리에 진짜 화면 고장이 왔어도 똑같이 묻혔을 것이다.

    그래서 결과를 하루 요약의 '할 일'로 올린다. 즉시 알림이 아닌 이유: 브리핑은
    이미 나갔고 사이트도 대개 떠 있다 — 새벽에 깨울 일은 아니지만, 사람이 한 번
    열어 봐야 하는 일이다. min_occurrences=1: 하루 한 번 도는 검사라 '두 번
    연속'을 기다리면 이틀을 잃는다.
    """
    normalized = str(outcome or "").strip().lower()
    if normalized != "failure":
        return []
    return [AlertSignal(
        key="quality:render-smoke-failure", scope="render_smoke",
        severity="warning", level=LEVEL_ATTENTION,
        title="사이트 화면 점검이 실패했습니다",
        detail=("배포 뒤 실제 브라우저로 사이트를 열어 본 점검에서 화면 일부가 "
                "그려지지 않았습니다."),
        impact=("텔레그램 브리핑은 정상입니다. 사이트의 일부 화면이 독자에게 비어 "
                "보이거나 깨져 보일 수 있습니다."),
        action=("사이트를 직접 열어 홈과 보고서 탭이 제대로 보이는지 확인해 주세요. "
                "무엇이 실패했는지는 Daily Brief 실행 기록의 '라이브 화면 검증' 단계에 "
                "있습니다."),
        technical=(f"render-smoke step outcome={normalized}. "
                   "실패 항목·미완료 요청·JS 오류는 web/tests/render_smoke.mjs 출력에 "
                   "'렌더링 스모크 실패:' 아래로 찍힌다."),
        observation_id=str(observation_id).strip(), min_occurrences=1,
    )]


def latest_data_gate_record(records: Iterable[Mapping]) -> Mapping | None:
    """Return the newest usable quality record from an append-only log."""
    latest = None
    latest_key = ""
    for row in records:
        if not isinstance(row, Mapping) or row.get("record_type") != "data_quality_gate":
            continue
        key = str(row.get("generated_at") or row.get("date") or "")
        if latest is None or key >= latest_key:
            latest, latest_key = row, key
    return latest


def previous_data_gate_record(records: Iterable[Mapping],
                              current: Mapping | None) -> Mapping | None:
    """``current`` 바로 앞 회차의 게이트 기록. 없으면 ``None``.

    "새로 생긴 문제"와 "이전부터 자동 처리 중인 문제"를 가르려면 어제의 나가
    필요하다. delivery_log 는 이미 회차마다 이 줄을 쌓고 있으므로 상태 파일을
    새로 만들지 않는다 (data_gate_metrics.previous_candidate_records 와 같은 이유).
    """
    if not isinstance(current, Mapping):
        return None
    current_key = str(current.get("generated_at") or current.get("date") or "")
    current_observation = str(current.get("observation_id") or "")
    best = None
    best_key = ""
    for row in records:
        if not isinstance(row, Mapping) or row.get("record_type") != "data_quality_gate":
            continue
        key = str(row.get("generated_at") or row.get("date") or "")
        if key >= current_key:
            continue
        # 같은 workflow run 의 재시도는 '앞 회차'가 아니다 — 같은 회차다.
        if current_observation and str(row.get("observation_id") or "") == current_observation:
            continue
        if best is None or key > best_key:
            best, best_key = row, key
    return best


QUALITY_WINDOW = timedelta(hours=24)

# 큐레이션(기사 요약) 호출 실패의 원인별 문장. 원인에 따라 할 일이 정반대라
# 문장을 한 벌로 두면 반드시 한쪽이 틀린다 — 결제·한도는 사람이 풀어야 하고,
# 서버 혼잡은 기다리면 풀린다.
_CURATION_HELD = ("요약 못 한 기사는 버리지 않고 보류했다가 풀린 뒤 다시 요약합니다. "
                  "오래 걸리면 그 사이 기사 일부는 놓칠 수 있습니다. 이미 나간 브리핑과 "
                  "사이트는 그대로입니다.")
_CURATION_RETRY = ("해당 기사는 다음 수집(약 3시간 뒤)에서 다시 요약해 늦게 들어갑니다. "
                   "두 번 연속 실패한 기사만 빠질 수 있습니다.")
_CURATION_FAILURE_TEXT: dict[str, dict[str, str]] = {
    "billing": {
        "title": "Gemini 선불 크레딧이 떨어져 기사 요약이 멈췄습니다",
        "detail": "기사 {lost}건을 AI로 요약하지 못했습니다. 구글이 '결제가 필요하다'고 답했습니다.",
        "impact": "충전 전까지 새 기사가 브리핑에 들어가지 않습니다. " + _CURATION_HELD,
        "action": ("Google AI Studio 결제 화면에서 크레딧을 충전해 주세요. "
                   "충전하면 다음 수집부터 자동으로 풀립니다."),
    },
    "spending_cap": {
        "title": "Gemini 월 지출 한도에 걸려 기사 요약이 멈췄습니다",
        "detail": ("기사 {lost}건을 AI로 요약하지 못했습니다. 구글이 '이번 달 지출 한도를 "
                   "넘었다'고 답했습니다."),
        "impact": "한도를 올리기 전까지 새 기사가 브리핑에 들어가지 않습니다. " + _CURATION_HELD,
        "action": ("Google AI Studio 결제(Billing) 화면에서 월 지출 한도를 올려 주세요. "
                   "올리면 다음 수집부터 자동으로 풀립니다."),
    },
    "quota": {
        "title": "Gemini 사용 한도에 걸려 기사 요약이 멈췄습니다",
        "detail": "기사 {lost}건을 AI로 요약하지 못했습니다. 구글이 '호출 한도를 넘었다'고 답했습니다.",
        "impact": "한도가 풀릴 때까지 새 기사가 브리핑에 들어가지 않습니다. " + _CURATION_HELD,
        "action": ("하루 한도라면 구글 기준 자정(한국 시각 오후 4~5시)에 풀립니다. 매일 "
                   "반복되면 유료 키 전환이나 호출량 점검이 필요합니다."),
    },
    "config": {
        "title": "Gemini 설정 오류로 기사 요약이 멈췄습니다",
        "detail": ("기사 {lost}건을 AI로 요약하지 못했습니다. 구글이 '이 키로는 모델을 쓸 수 "
                   "없다'고 답했습니다."),
        "impact": ("고치기 전까지 매 수집이 같은 자리에서 실패합니다. 이미 나간 브리핑과 "
                   "사이트는 그대로입니다."),
        "action": "GitHub 저장소 설정의 Gemini 키와 모델 이름을 확인해 주세요.",
    },
    "overloaded": {
        "title": "구글 AI 서버가 붐벼 기사 요약이 늦어졌습니다",
        "detail": ("기사 {lost}건을 이번 수집에서 AI로 요약하지 못했습니다. 구글이 '지금 "
                   "요청이 몰려 있다'고 답했습니다."),
        "impact": _CURATION_RETRY,
        "action": "필요 없음 — 구글 쪽 일시 혼잡이라 기다리면 풀립니다.",
    },
    "timeout": {
        "title": "AI 요약 응답이 늦어 기사 일부를 다시 요약합니다",
        "detail": "기사 {lost}건의 AI 요약 응답이 제때 오지 않았습니다.",
        "impact": _CURATION_RETRY,
        "action": "필요 없음 — 다음 수집에서 다시 요약합니다.",
    },
    "other": {
        "title": "기사 일부를 AI로 요약하지 못했습니다",
        "detail": "기사 {lost}건을 이번 수집에서 AI로 요약하지 못했습니다. 원인은 확인되지 않았습니다.",
        "impact": _CURATION_RETRY,
        "action": ("필요 없음 — 다음 수집에서 다시 요약합니다. 하루 넘게 이어지면 "
                   "워크플로 로그의 '큐레이션 실패' 줄을 확인해 주세요."),
    },
}
_CURATION_FAILURE_NEEDS_HUMAN = frozenset({"billing", "spending_cap", "quota", "config"})


def curation_failure_kind(failures: Iterable[Mapping]) -> str:
    """유실 기록의 원인. 사람 손이 필요한 것이 섞여 있으면 그쪽이 이긴다.

    라벨(``reasons``)과 함께 기사별 원문 응답(``items[].reason``)도 본다 — 라벨이
    생기기 전 기록은 503 도 402 도 전부 ``other`` 였다.
    """
    labels: set[str] = set()
    texts: list[str] = []
    for row in failures:
        if not isinstance(row, Mapping):
            continue
        if isinstance(row.get("reasons"), Mapping):
            labels.update(str(key) for key in row["reasons"])
        for item in row.get("items") or []:
            if isinstance(item, Mapping):
                texts.append(str(item.get("reason") or ""))
    blob = " ".join(texts).lower()
    if "billing" in labels or "http 402" in blob or "prepaid" in blob:
        return "billing"
    if "spending cap" in blob:
        return "spending_cap"
    if "quota" in labels:
        return "quota"
    if "config" in labels:
        return "config"
    if ("overloaded" in labels or "http 503" in blob or "unavailable" in blob
            or "high demand" in blob):
        return "overloaded"
    if "timeout" in labels or "truncated" in labels:
        return "timeout"
    return "other"


def _in_quality_window(row: Mapping, date: str, now: datetime | None,
                       window: timedelta) -> bool:
    if now is None:
        return str(row.get("date") or "") == date
    at = _parse_time(row.get("generated_at"))
    if at is None:
        return str(row.get("date") or "") == date
    now_utc = _utc_now(now)
    # 몇 분 앞선 기록은 같은 회차의 시계 차이다.
    return now_utc - window <= at <= now_utc + timedelta(minutes=10)


def daily_quality_signals(records: Iterable[Mapping], date: str, *,
                          now: datetime | None = None,
                          window: timedelta = QUALITY_WINDOW,
                          ) -> tuple[list[AlertSignal], set[str]]:
    """Aggregate recent persisted quality events into alert signals.

    The returned scopes tell :func:`evaluate_alerts` which older alerts may be
    resolved.  A data-gate record also closes the curation-failure window: if no
    failures were logged in the window, the earlier failure alert can resolve.

    ``now`` 를 주면 **달력 날짜가 아니라 최근 24시간**을 본다. 날짜로 자르면 자정이
    지나는 순간 어제의 기록이 통째로 사라져 '해결됐다'가 된다 — 실측 2026-09-13~27
    품질 이벤트의 '✅ 해결됨' 19건이 전부 자정 직후 첫 수집(00:42~00:51)에 나갔다.
    고쳐진 것이 아니라 날짜가 바뀐 것이었고, 같은 날 다시 생기면 '재발'이라 쿨다운을
    건너뛰고 또 알렸다. 24시간 창에서 '해결'은 '24시간 동안 다시 안 생겼다'는 뜻이다.
    ``now`` 가 없으면 예전처럼 ``date`` 하루만 본다.
    """
    records = list(records)
    rows = [row for row in records
            if isinstance(row, Mapping) and _in_quality_window(row, date, now, window)]
    signals: list[AlertSignal] = []
    scopes: set[str] = set()

    gates = [row for row in rows if row.get("record_type") == "data_quality_gate"]
    if gates:
        latest = latest_data_gate_record(gates)
        signals.extend(data_gate_signals(
            latest, previous_data_gate_record(records, latest)))
        scopes.update({"data_gate", "curation"})

    failures = [row for row in rows if row.get("record_type") == "curation_failure"]
    if failures:
        scopes.add("curation")
        lost = sum(_nonnegative_int(row.get("lost")) for row in failures)
        reasons: dict[str, int] = {}
        for row in failures:
            raw_reasons = row.get("reasons")
            if not isinstance(raw_reasons, Mapping):
                continue
            for reason, count in raw_reasons.items():
                reasons[str(reason)] = reasons.get(str(reason), 0) + _nonnegative_int(count)
        reason_text = ", ".join(f"{key} {value}건" for key, value in sorted(reasons.items())) or "원인 미분류"
        latest_id = max(str(row.get("generated_at") or "") for row in failures)
        kind = curation_failure_kind(failures)
        spec = _CURATION_FAILURE_TEXT[kind]
        # 사람이 손대야 풀리는 것(결제·한도·설정)만 조치 필요다. 구글 서버 혼잡(503)은
        # 건수가 커도 다음 수집이 다시 요약한다 — 예전에는 10건 이상이면 무조건
        # '외부 API 한도·키 상태를 확인해 주세요'(🚨)였고, 실측 7회 중 6회가 503 이었다.
        needs_human = kind in _CURATION_FAILURE_NEEDS_HUMAN
        signals.append(AlertSignal(
            key="quality:curation-failure", scope="curation",
            severity="critical" if needs_human else "warning",
            level=LEVEL_ACTION if needs_human else LEVEL_ATTENTION,
            title=spec["title"],
            detail=spec["detail"].format(lost=lost),
            impact=spec["impact"],
            action=spec["action"],
            technical=f"records={len(failures)} lost={lost} kind={kind} reasons={reason_text}",
            observation_id=f"{date}:{latest_id}:{lost}",
            # 원인이 같으면 건수가 흔들려도 같은 소식이다. 원인이 바뀌면 다시 말한다.
            fingerprint=f"kind={kind}",
            # 사람이 할 일이 있으면 바로, 기다리면 풀리는 것은 한 번 더 났을 때만.
            min_occurrences=1 if needs_human else 2,
        ))

    selection_rows = [row for row in rows if row.get("record_type") == "selection_stats"]
    if selection_rows:
        scopes.add("selection")
        latest = max(selection_rows, key=lambda row: str(row.get("generated_at") or ""))
        observation_id = str(latest.get("generated_at") or date)
        regions = [latest.get("domestic"), latest.get("overseas")]
        regions = [row for row in regions if isinstance(row, Mapping)]
        missing = sum(_nonnegative_int(row.get("features_missing")) for row in regions)
        candidates = sum(_nonnegative_int(row.get("candidate_count")) for row in regions)
        selected = sum(_nonnegative_int(row.get("selected_count")) for row in regions)
        status = latest.get("pipeline_status")
        if status not in (None, "ok"):
            # ``partial`` 은 daily_brief 가 '브리핑 중 하나 이상이 발송에 실패했다'는
            # 뜻으로만 쓴다. 그 사실을 그대로 말해야 운영자가 무엇을 볼지 안다.
            partial_send = str(status) == "partial"
            signals.append(AlertSignal(
                key="quality:brief-partial", scope="selection", severity="critical",
                level=LEVEL_ACTION,
                title=("일부 브리핑이 발송되지 못했습니다" if partial_send else
                       "일일 브리핑이 끝까지 처리되지 않았습니다"),
                detail=("오늘 준비된 브리핑 중 일부가 텔레그램으로 나가지 못했습니다."
                        if partial_send else "브리핑 처리가 도중에 멈췄습니다."),
                impact=("그 브리핑은 구독자에게 가지 않았습니다. 사이트와 나머지 "
                        "브리핑은 정상입니다."),
                action=("발송 결과를 확인하고 필요하면 워크플로를 다시 실행해 주세요 "
                        "— 재발송 창은 제한돼 있습니다."),
                technical=(f"pipeline_status={status} "
                           f"candidates={candidates} selected={selected}"),
                observation_id=observation_id, min_occurrences=1,
            ))
        if missing:
            signals.append(AlertSignal(
                key="quality:features-missing", scope="selection",
                level=LEVEL_ATTENTION,
                title="일부 기사에서 랭킹 분석값이 비었습니다",
                detail=f"기사 {missing}건이 분석값 없이 순위 계산에 들어갔습니다.",
                impact=IMPACT_NONE + " 순위 정확도만 조금 낮아집니다.",
                action=ACTION_WATCH,
                technical=f"features_missing={missing}",
                fingerprint=count_fingerprint("features-missing", missing),
                observation_id=observation_id, min_occurrences=2,
            ))
        if candidates and not selected:
            signals.append(AlertSignal(
                key="quality:empty-selection", scope="selection", severity="critical",
                level=LEVEL_ACTION,
                title="후보 기사는 있는데 브리핑 선정이 0건입니다",
                detail=f"후보 {candidates}건이 있었지만 최종 선정이 비었습니다.",
                impact="오늘 브리핑이 비어 나갔을 수 있습니다.",
                action="즉시 확인이 필요합니다 — 선정 단계 로그를 봐 주세요.",
                technical=f"candidates={candidates} selected=0",
                observation_id=observation_id, min_occurrences=1,
            ))

    # Extension contract for quality gates owned by other modules.  They can
    # append a record without coupling this monitor to their internal schema.
    # 운영자 문장(impact/action/technical/level)도 같은 계약으로 실어 보낸다 —
    # 무슨 일인지 아는 곳이 그 문장을 쓰는 것이 맞다.
    explicit = [row for row in rows if row.get("record_type") == "quality_event"]
    if explicit:
        scopes.add("quality_event")
    for row in explicit:
        key = str(row.get("alert_key") or "").strip()
        title = str(row.get("title") or "").strip()
        if not key or not title or row.get("active") is False:
            continue
        signals.append(AlertSignal(
            key=f"quality-event:{key}", scope="quality_event", title=title,
            detail=str(row.get("detail") or ""), severity=str(row.get("severity") or "warning"),
            impact=str(row.get("impact") or ""), action=str(row.get("action") or ""),
            technical=str(row.get("technical") or ""), level=str(row.get("level") or ""),
            fingerprint=str(row.get("fingerprint") or ""),
            observation_id=str(row.get("generated_at") or date),
            min_occurrences=max(1, _nonnegative_int(row.get("min_occurrences")) or 2),
            # 품질 이벤트는 '자동으로 이렇게 처리했다'는 기록이다. 기록 쪽이 즉시를
            # 명시하지 않으면 아침 요약으로 모은다(대본 문단·보류·격리 전부).
            delivery=str(row.get("delivery") or DELIVERY_DIGEST),
        ))

    return signals, scopes


def _empty_alert_state() -> dict:
    return {"version": STATE_VERSION, "items": {}}


def _signal_from_row(key: str, row: Mapping) -> AlertSignal:
    """저장된 항목을 다시 알림으로 되살린다(미발송 재시도·해결 통지 공용)."""
    return AlertSignal(
        key=key,
        scope=str(row.get("scope") or "quality"),
        title=str(row.get("title") or key),
        detail=str(row.get("detail") or ""),
        severity=str(row.get("severity") or "warning"),
        observation_id=str(row.get("last_observation_id") or ""),
        min_occurrences=max(1, _nonnegative_int(row.get("min_occurrences")) or 1),
        impact=str(row.get("impact") or ""),
        action=str(row.get("action") or ""),
        technical=str(row.get("technical") or ""),
        level=str(row.get("level") or ""),
        fingerprint=str(row.get("fingerprint") or ""),
        delivery=row_delivery(key, row),
    ).normalized()


def row_delivery(key: str, row: Mapping) -> str:
    """저장된 행의 갈래. 이 필드가 생기기 전 행은 키 모양으로 되짚는다."""
    stored = str(row.get("delivery") or "")
    if stored in _DELIVERIES:
        return stored
    if key.startswith("quality-event:") or (
            key.startswith("source:") and key != "source:collection-pipeline-failure"):
        return DELIVERY_DIGEST
    level = str(row.get("level") or "")
    if level not in _LEVEL_LABELS:
        level = default_level(str(row.get("severity") or "warning"))
    return default_delivery(key, level)


# 기록 창(최근 24시간)으로 판정하는 갈래. 여기서 '풀렸다'는 '24시간 동안 다시 안
# 생겼다'는 뜻이고, 나머지는 '그다음 실행에서 정상으로 확인됐다'는 뜻이다.
_WINDOW_SCOPES = frozenset({"curation", "selection", "quality_event", "data_gate"})


def _resolution_signal(key: str, row: Mapping) -> AlertSignal:
    """이미 알린 문제가 스스로 사라졌다는 통지.

    없으면 운영자는 어제 받은 🚨 가 아직 살아 있는지 알 수 없다. 상태가 닫혔다는
    말을 듣지 못하면 알림 하나가 끝없이 열린 채로 남는다. 예전 문장("이전에 알린
    문제가 사라졌습니다")은 **무엇이** 확인됐는지 말하지 않았다 — 자정에 날짜가 바뀐
    것도 같은 문장으로 나갔다.
    """
    base = _signal_from_row(key, row)
    resolved = _parse_time(row.get("resolved_at"))
    when = resolved.astimezone(KST).strftime("%H:%M") if resolved else ""
    if base.scope in _WINDOW_SCOPES:
        detail = "지난 24시간 동안 다시 생기지 않았습니다."
    else:
        detail = (f"{when} 실행에서 정상으로 확인됐습니다." if when
                  else "다음 실행에서 정상으로 확인됐습니다.")
    return AlertSignal(
        key=key, scope=base.scope, title=base.title,
        detail=detail,
        severity="info", level=LEVEL_RESOLVED,
        impact=IMPACT_NONE, action="필요 없음.",
        technical=f"resolved_at={row.get('resolved_at') or ''} was={base.severity}",
        observation_id=str(row.get("resolved_at") or base.observation_id),
        min_occurrences=1, delivery=DELIVERY_IMMEDIATE,
    ).normalized()


def _notified_this_episode(row: Mapping) -> bool:
    notified = _parse_time(row.get("last_notified_at"))
    if notified is None:
        return False
    started = _parse_time(row.get("first_seen_at"))
    return started is None or notified >= started


def evaluate_alerts(signals: Sequence[AlertSignal], previous: Mapping | None,
                    *, evaluated_scopes: set[str] | None = None,
                    now: datetime | None = None,
                    cooldown: timedelta = DEFAULT_ALERT_COOLDOWN,
                    immediate_only: bool = False) -> tuple[dict, list[AlertSignal]]:
    """Update alert streaks and return alerts due for notification.

    The same ``observation_id`` never advances a streak twice, which matters
    when a workflow is retried against the same metrics record.

    반복 통지 규칙은 둘로 갈린다.  ``fingerprint`` 가 없는 알림(진행 중인 장애)은
    예전처럼 쿨다운마다 다시 부른다 — 아직 살아 있다는 사실 자체가 소식이다.
    ``fingerprint`` 가 있는 알림은 **그 값이 달라졌을 때만** 다시 부른다.  매
    빌드마다 아카이브 전체를 다시 검사하는 무결성 게이트처럼, 같은 상태가 계속
    관측되는 것이 정상인 알림이 있기 때문이다(실측: 같은 격리 21건이 회차마다
    새 critical 로 5회 통지됐다).

    ``immediate_only`` 면 즉시 갈래(``delivery=immediate``)만 보낼 목록에 오른다.
    나머지도 상태는 똑같이 갱신된다 — 아침 요약이 그 상태를 읽는다. 요약 갈래는
    따로 울리지 않으므로 '해결됨'도 만들지 않는다.
    """
    now_dt = _utc_now(now)
    now_iso = _iso(now_dt)
    previous_items = previous.get("items") if isinstance(previous, Mapping) else {}
    previous_items = previous_items if isinstance(previous_items, Mapping) else {}
    items = {str(key): dict(value) for key, value in previous_items.items()
             if isinstance(value, Mapping)}

    normalized = [signal.normalized() for signal in signals if signal.key]
    by_key = {signal.key: signal for signal in normalized}
    scopes = set(evaluated_scopes or {signal.scope for signal in normalized})

    # Absence resolves only scopes the caller says it evaluated.  This prevents
    # a source-only crawler run from accidentally resolving data-quality alerts.
    for key, row in items.items():
        if row.get("scope") in scopes and key not in by_key and row.get("active"):
            row["active"] = False
            row["consecutive"] = 0
            row["resolved_at"] = now_iso
            # 알린 적 없는 문제의 '해결'은 소식이 아니다. 미발송분이 남아 있으면
            # 그 원본이 먼저 나가야 하므로 해결 통지를 만들지 않는다.
            #
            # '알린 적'은 **이번 사건에서**다. 예전에는 몇 주 전 한 번 알린 기록만
            # 있어도 해결 통지를 만들었다 — 실측 audio-script-claim-removed 는
            # 9/09 이후 경보가 한 번도 안 나갔는데 '✅ 해결됨'만 9번 나갔다.
            if (_notified_this_episode(row) and not row.get("pending_notification")
                    and (not immediate_only
                         or row_delivery(key, row) == DELIVERY_IMMEDIATE)):
                row["pending_resolution"] = True

    due: list[AlertSignal] = []
    for key, signal in by_key.items():
        row = dict(items.get(key) or {})
        same_observation = bool(signal.observation_id) and signal.observation_id == row.get("last_observation_id")
        was_active = bool(row.get("active"))
        # 해결됐던 문제가 다시 났다면 그것은 새 사고다 — 쿨다운을 기다리지 않는다.
        recurred = bool(row.get("resolved_at")) and not was_active
        if not same_observation:
            row["consecutive"] = (_nonnegative_int(row.get("consecutive")) + 1) if was_active else 1
        row.update({
            "scope": signal.scope,
            "active": True,
            "title": signal.title,
            "detail": signal.detail,
            "severity": signal.severity,
            "level": signal.level,
            "impact": signal.impact,
            "action": signal.action,
            "technical": signal.technical,
            "fingerprint": signal.fingerprint,
            "last_seen_at": now_iso,
            "last_observation_id": signal.observation_id,
            "min_occurrences": signal.min_occurrences,
            "delivery": signal.delivery,
        })
        # 다시 살아난 문제는 새 사고다 — 아직 못 보낸 해결 통지는 의미를 잃는다.
        row.pop("pending_resolution", None)
        if not was_active:
            row["first_seen_at"] = now_iso
            row.pop("resolved_at", None)
            # 재발이면 지문이 같아도 다시 알린다. 그러지 않으면 한 번 해결된
            # 문제는 두 번 다시 통지되지 않는다.
            row.pop("last_notified_fingerprint", None)

        last_notified = _parse_time(row.get("last_notified_at"))
        escalated = (_SEVERITY_RANK.get(signal.severity, 1) >
                     _SEVERITY_RANK.get(str(row.get("last_notified_severity") or "info"), 0))
        if last_notified is None or escalated or recurred:
            repeatable = True
        else:
            cooldown_elapsed = now_dt - last_notified >= cooldown
            # 지문은 **줄이기만 한다.** 쿨다운이 지났어도 상태가 그대로면 같은 말을
            # 다시 하지 않는다. 반대로 지문이 달라졌다고 쿨다운을 건너뛰지도 않는다
            # — 그러면 회차마다 건수만 흔들리는 알림이 3시간마다 울린다.
            repeatable = signal.renotify and cooldown_elapsed and (
                not signal.fingerprint or
                signal.fingerprint != str(row.get("last_notified_fingerprint") or ""))
        if immediate_only and signal.delivery != DELIVERY_IMMEDIATE:
            # 요약·개발 갈래는 여기서 울리지 않는다. 옛 규칙에서 미발송으로 남은
            # 표시도 지운다 — 남겨 두면 아래 재시도 루프가 그대로 다시 보낸다.
            row["pending_notification"] = False
            items[key] = row
            continue
        if _nonnegative_int(row.get("consecutive")) >= signal.min_occurrences and repeatable:
            due.append(signal)
            # Keep the payload retryable even if the underlying condition
            # recovers before an administrator channel becomes available.
            row["pending_notification"] = True
        items[key] = row

    due_keys = {signal.key for signal in due}
    for key, row in items.items():
        if key in due_keys or not row.get("pending_notification"):
            continue
        if immediate_only and row_delivery(key, row) != DELIVERY_IMMEDIATE:
            row["pending_notification"] = False
            continue
        due.append(_signal_from_row(key, row))
        due_keys.add(key)

    for key, row in items.items():
        if key in due_keys or not row.get("pending_resolution"):
            continue
        due.append(_resolution_signal(key, row))

    return {"version": STATE_VERSION, "updated_at": now_iso, "items": items}, due


def mark_notified(state: Mapping, alerts: Sequence[AlertSignal],
                  now: datetime | None = None) -> dict:
    """Record successful delivery.  Call only after the sender succeeds."""
    result = {"version": STATE_VERSION, "updated_at": _iso(now), "items": {}}
    raw_items = state.get("items") if isinstance(state, Mapping) else {}
    if isinstance(raw_items, Mapping):
        result["items"] = {str(key): dict(value) for key, value in raw_items.items()
                           if isinstance(value, Mapping)}
    sent_at = _iso(now)
    for signal in alerts:
        row = result["items"].get(signal.key)
        if row is None:
            continue
        if signal.level == LEVEL_RESOLVED:
            # 해결 통지는 '알림을 보냈다'가 아니라 '닫혔다'는 기록이다.
            # last_notified_* 를 건드리면 다음 재발의 에스컬레이션 판정이 흐려진다.
            row.pop("pending_resolution", None)
            row["resolution_notified_at"] = sent_at
            continue
        row["last_notified_at"] = sent_at
        row["last_notified_severity"] = signal.severity
        row["last_notified_fingerprint"] = signal.fingerprint
        row["notifications"] = _nonnegative_int(row.get("notifications")) + 1
        row["pending_notification"] = False
    return result


def _level_of(signal: AlertSignal) -> str:
    return signal.level if signal.level in _LEVEL_LABELS else default_level(signal.severity)


def format_admin_alerts(alerts: Sequence[AlertSignal], *, max_chars: int = 3500,
                        run_url: str = "") -> str:
    """즉시 알림 한 통. 첫 줄이 결론이다 — 할 일이 있나, 몇 건인가.

    블록마다 **무슨 일 → 영향 → 할 일** 순서다. 기술 값(해시·예외·비율)은 여기
    싣지 않는다 — 실행 로그(:func:`format_technical_log`)에 그대로 남고, 끝에 그
    실행 기록 링크를 붙인다. 예전에는 `상세: consecutive_bozo=3 usable=10/10 ...`
    같은 줄이 텔레그램 본문에 그대로 나갔다.
    """
    open_alerts = [signal for signal in alerts if _level_of(signal) != LEVEL_RESOLVED]
    resolved = [signal for signal in alerts if _level_of(signal) == LEVEL_RESOLVED]
    order = {LEVEL_ACTION: 0, LEVEL_ATTENTION: 1, LEVEL_INFO: 2}
    open_alerts.sort(key=lambda row: (order.get(_level_of(row), 3),
                                      -_SEVERITY_RANK.get(row.severity, 1)))
    todo = sum(1 for signal in open_alerts if _level_of(signal) == LEVEL_ACTION)
    if todo:
        head = f"🚨 할 일 {todo}건"
    elif open_alerts:
        head = f"⚠️ 확인 {len(open_alerts)}건"
    else:
        head = "✅ 풀렸습니다"
    if open_alerts and resolved:
        head += f" · 풀림 {len(resolved)}건"
    lines = [f"{head} · 뉴클렌스 운영"]

    blocks: list[str] = []
    for signal in open_alerts:
        icon = _LEVEL_LABELS[_level_of(signal)][0]
        block = [f"\n{icon} {signal.title}"]
        if signal.detail:
            block.append(f"무슨 일: {signal.detail}")
        if signal.impact:
            block.append(f"영향: {signal.impact}")
        if signal.action:
            block.append(f"할 일: {signal.action}")
        blocks.append("\n".join(block))
    for signal in resolved:
        blocks.append(f"\n✅ 풀림 · {signal.title}\n{signal.detail} 할 일 없음.")

    footer = f"\n실행 기록: {run_url}" if run_url else ""
    for text in blocks:
        if len("\n".join(lines)) + len(text) + len(footer) > max_chars:
            lines.append("\n• 나머지는 실행 기록에서 확인해 주세요.")
            break
        lines.append(text)
    return ("\n".join(lines) + footer)[:max_chars]


def format_technical_log(alerts: Sequence[AlertSignal]) -> str:
    """실행 로그용 한 줄씩. 운영자 문장에서 뺀 값은 여기서 전부 보존한다."""
    return "\n".join(
        f"[ops-monitor] alert key={signal.key} level={_level_of(signal)} "
        f"severity={signal.severity} scope={signal.scope} "
        f"observation={signal.observation_id or 'n/a'} "
        f"fingerprint={signal.fingerprint or 'n/a'} :: {signal.technical or signal.detail}"
        for signal in alerts)


def call_sender(sender: Callable[..., object], message: str, *, silent: bool) -> object:
    """``silent`` 을 받는 발송기에만 넘긴다(테스트의 한 인자 발송기는 그대로 산다)."""
    try:
        parameters = inspect.signature(sender).parameters
    except (TypeError, ValueError):
        parameters = {}
    if "silent" in parameters or any(
            parameter.kind is inspect.Parameter.VAR_KEYWORD
            for parameter in parameters.values()):
        return sender(message, silent=silent)
    return sender(message)


def notify_alerts(state: Mapping, alerts: Sequence[AlertSignal],
                  sender: Callable[[str], object], *,
                  now: datetime | None = None, run_url: str = "") -> tuple[dict, dict]:
    """Send one aggregate message without allowing notification failure to raise.

    This function deliberately accepts an injected callable.  Production can
    pass a thin Telegram adapter; tests and local analysis never need secrets or
    network access.

    '풀렸습니다'만 있는 통은 소리 없이 보낸다 — 좋은 소식으로 새벽에 깨울 이유가 없다.
    """
    if not alerts:
        return dict(state), {"sent": False, "count": 0, "error": ""}
    message = format_admin_alerts(alerts, run_url=run_url)
    silent = all(_level_of(signal) == LEVEL_RESOLVED for signal in alerts)
    try:
        response = call_sender(sender, message, silent=silent)
        if isinstance(response, Mapping) and response.get("ok") is False:
            raise RuntimeError(str(response.get("description") or "sender returned ok=false"))
    except Exception as exc:  # monitoring must never break the main job
        return dict(state), {
            "sent": False, "count": len(alerts),
            "error": f"{type(exc).__name__}: {exc}"[:300],
            "message": message,
        }
    return mark_notified(state, alerts, now=now), {
        "sent": True, "count": len(alerts), "error": "", "message": message,
    }


def alert_debug_rows(alerts: Sequence[AlertSignal]) -> list[dict]:
    """JSON-friendly representation for logs and dry runs."""
    return [asdict(alert.normalized()) for alert in alerts]
