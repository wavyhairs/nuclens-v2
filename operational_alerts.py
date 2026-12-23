"""CLI adapter for :mod:`operational_monitoring`.

Run after ``news_bot.py`` to persist the latest ``source_yield`` snapshot, and
again after ``data_gate_metrics.py`` to evaluate daily quality records::

    python operational_alerts.py --notify

The command never raises into collection/deploy code.  Its CLI returns non-zero
when state persistence or a requested notification fails, so GitHub Actions can
show a warning while ``continue-on-error`` keeps the main pipeline running.
The public ``TELEGRAM_CHAT_ID`` is never a fallback.  No notification is marked
delivered until Telegram actually returns success.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Mapping

import operational_digest as digest
import operational_monitoring as monitor


try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except (AttributeError, ValueError):
    pass


ROOT = Path(__file__).parent
SENT_FILE = ROOT / "sent.json"
DELIVERY_LOG = ROOT / "delivery_log.jsonl"
WEEKLY_REPORTS_FILE = ROOT / "weekly_reports.json"
CHANNEL_OUTBOX_FILE = ROOT / "channel_outbox.json"
CRAWL_RUNS_FILE = ROOT / "crawl_runs.json"
KST = timezone(timedelta(hours=9))


def weekly_delivery_snapshot(now: datetime, *, channel_required: bool,
                             reports_path: Path | None = None,
                             channel_path: Path | None = None) -> dict | None:
    """주간 판세가 어디까지 나갔는가. 판정 규칙은 게이트 하나만 갖는다.

    Weekly 워크플로 자체는 자기가 죽은 것을 못 알린다(startup_failure 는 잡이
    뜨기 전이다). 그래서 3시간마다 도는 crawl 이 같은 파일을 읽어 대신 본다 —
    읽는 규칙이 갈라지면 한쪽은 반드시 틀린 말을 하므로 게이트 함수를 그대로 쓴다.
    """
    try:
        sys.path.insert(0, str(ROOT / "tools"))
        import weekly_trigger_gate
        return weekly_trigger_gate.delivery_snapshot(
            now=now,
            reports_path=reports_path or WEEKLY_REPORTS_FILE,
            channel_path=channel_path or CHANNEL_OUTBOX_FILE,
            channel_required=channel_required)
    except Exception as exc:  # noqa: BLE001 — 알림 경로는 절대 수집을 죽이지 않는다
        print(f"[ops-monitor] 주간 발송 상태를 읽지 못했습니다: {type(exc).__name__}: {exc}")
        return None


def _read_object(path: Path) -> dict | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        print(f"[ops-monitor] 상태 읽기 실패, 파일 보존: {path.name}: {exc}")
        return None
    if not isinstance(value, dict):
        print(f"[ops-monitor] 상태 형식 오류, 파일 보존: {path.name}")
        return None
    return value


def _read_jsonl(path: Path) -> list[dict]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (FileNotFoundError, OSError, UnicodeError) as exc:
        print(f"[ops-monitor] 품질 로그 읽기 건너뜀: {exc}")
        return []
    rows = []
    for line in lines:
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows


def _write_object(path: Path, value: dict) -> bool:
    """Atomic best-effort save; never replace a good file with partial JSON."""
    tmp = path.with_name(path.name + ".ops-monitor.tmp")
    try:
        tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        tmp.replace(path)
        return True
    except OSError as exc:
        print(f"[ops-monitor] 상태 저장 실패(비치명): {exc}")
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        return False


def expected_source_specs() -> dict[str, object]:
    """Read the crawler's post-admin-override source list without duplicating it."""
    try:
        import news_bot
        def spec(row: Mapping, kind: str) -> object:
            profile = str(row.get("monitoring_profile") or "").strip()
            return {"kind": kind, "monitoring_profile": profile} if profile else kind

        return {
            **{str(row["name"]): spec(
                row, "official" if row.get("source_kind") == "official" else "feed")
               for row in news_bot.RSS_SOURCES if row.get("name")},
            **{str(row["name"]): spec(row, "official") for row in news_bot.OFFICIAL_DIRECT_SOURCES
               if row.get("name")},
        }
    except Exception as exc:  # source snapshot itself still remains usable
        print(f"[ops-monitor] 수집원 목록 로드 실패, 관측된 이름만 사용: {exc}")
        return {}


def prune_nonactionable_source_state(state: dict, health: dict,
                                     specs: Mapping, retired: set[str]) -> None:
    """Drop obsolete source warnings without emitting misleading resolutions."""
    health_sources = health.get("sources") if isinstance(health.get("sources"), dict) else {}
    for name in retired:
        health_sources.pop(name, None)

    quiet = set()
    for name, value in specs.items():
        if isinstance(value, Mapping) and value.get("monitoring_profile") == "low_frequency":
            quiet.add(str(name))

    alerts = state.get("operational_alerts")
    items = alerts.get("items") if isinstance(alerts, dict) else None
    if not isinstance(items, dict):
        return
    for key in list(items):
        if any(key.startswith(f"source:{name}:") for name in retired):
            items.pop(key, None)
            continue
        if any(key in {f"source:{name}:empty", f"source:{name}:stale"} for name in quiet):
            items.pop(key, None)


# ── 관리자 채팅 진단 ────────────────────────────────────────────────────────
#
# 텔레그램이 주는 말은 `chat not found` 한 줄이다. 그 한 줄은 **무엇을 고쳐야
# 하는지 아무것도 말하지 않는다** — 그래서 이 경고는 3시간마다 새로 찍히면서
# 몇 주씩 방치된다(실측 2026-08-17: 회차마다 같은 400 이 반복).
#
# 여기서 하는 일은 원인을 좁혀 주는 것이다. 다만 **값 자체는 절대 로그에 남기지
# 않는다** — Actions 로그는 저장소를 보는 사람 누구나 읽고, 채팅 ID 는 그 자체로
# 대화 상대를 특정한다. 값의 '모양'만 말한다.

# 재시도로 낫지 않는 응답. 나머지(5xx·네트워크)는 다음 회차에 저절로 풀릴 수 있다.
PERMANENT_CHAT_ERRORS = (
    "chat not found",
    "bot was blocked by the user",
    "bot was kicked",
    "user is deactivated",
    "not enough rights",
    "have no rights",
    "bot can't initiate conversation",
)


def is_permanent_chat_error(description: str) -> bool:
    lowered = str(description or "").lower()
    return any(hint in lowered for hint in PERMANENT_CHAT_ERRORS)


def describe_admin_chat_id(raw: object, public_chat_id: object = "") -> str:
    """설정값의 **모양**만 보고 다음에 확인할 것을 한 줄로 말한다.

    실제로 자주 나는 원인 순서대로 본다. 첫 번째(공백·따옴표가 섞인 값)는
    시크릿을 붙여 넣을 때 생기고, 화면에서는 보이지 않아 제일 오래 산다.
    """
    value = str(raw or "")
    stripped = value.strip()
    if not stripped:
        return "값이 비어 있습니다 — 시크릿이 등록되지 않았거나 빈 문자열입니다."
    if stripped != value or any(ch in stripped for ch in "'\"\n\r\t "):
        return ("값에 공백·따옴표가 섞여 있습니다 — 시크릿을 따옴표 없이 한 줄로 "
                "다시 등록하세요(붙여 넣을 때 가장 흔한 원인입니다).")
    if stripped.startswith("@"):
        return ("채널 username 형태입니다 — 공개 채널이어야 하고 봇이 그 채널의 "
                "관리자여야 합니다. 비공개 채널이면 숫자 ID(-100…)를 쓰세요.")
    if stripped.startswith("-100"):
        return ("슈퍼그룹·채널 ID 형태입니다 — 봇이 그 방에 아직 있는지, "
                "내보내진 것은 아닌지 확인하세요.")
    if stripped.startswith("-"):
        return ("옛 그룹 ID 형태입니다 — 그룹이 슈퍼그룹으로 승격되면 ID 가 "
                "`-100…` 으로 **바뀝니다.** 새 ID 로 갱신하세요.")
    if not stripped.lstrip("-").isdigit():
        return "숫자도 @username 도 아닙니다 — 채팅 ID 형식이 아닙니다."
    if stripped == str(public_chat_id or "").strip():
        return ("공개 채널과 같은 ID 인데 그 방에도 닿지 못했습니다 — 봇 토큰이 "
                "바뀌었거나 대화가 삭제됐는지 확인하세요.")
    return ("개인 대화 ID 형태입니다 — 그 사람이 봇에게 먼저 /start 를 눌러야 "
            "봇이 말을 걸 수 있습니다. 아직 누른 적이 없다면 이 오류가 납니다.")


def run_url_from_env() -> str:
    """이 실행의 GitHub Actions 기록 주소. 즉시 알림 끝에 붙인다(기술 상세는 거기 있다)."""
    server = os.environ.get("GITHUB_SERVER_URL", "").rstrip("/")
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    run_id = os.environ.get("GITHUB_RUN_ID", "")
    return f"{server}/{repo}/actions/runs/{run_id}" if server and repo and run_id else ""


def telegram_sender_from_env() -> Callable[[str], object] | None:
    """Return an admin-only sender when both dedicated values are present.

    ``TELEGRAM_CHAT_ID`` is the public briefing channel and is intentionally
    never used as a fallback.  A missing admin chat means log-only operation.
    """
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    admin_chat_id = os.environ.get("TELEGRAM_ADMIN_CHAT_ID")
    if not token or not admin_chat_id:
        return None

    def send(message: str, *, silent: bool = False) -> object:
        # Deliberately not telegram_send: its default target is the public
        # briefing chat.  This adapter takes no chat argument at all, so it
        # cannot silently route an operational warning to subscribers.
        payload = {
            "chat_id": admin_chat_id,
            "text": message,
            "disable_web_page_preview": "true",
        }
        if silent:
            # 하루 요약·'풀렸습니다'는 소리 없이 쌓인다 — 새벽에 울릴 이유가 없다.
            payload["disable_notification"] = "true"
        request = urllib.request.Request(
            f"https://api.telegram.org/bot{token}/sendMessage",
            data=urllib.parse.urlencode(payload).encode("utf-8"),
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return json.loads(response.read())
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")[:300]
            description = body
            try:
                description = json.loads(body).get("description") or body
            except (json.JSONDecodeError, AttributeError):
                pass
            if is_permanent_chat_error(description):
                # 재시도로 낫지 않는다. 텔레그램이 준 말 뒤에 **다음에 할 일**을
                # 붙인다 — 그러지 않으면 같은 400 이 3시간마다 새로 찍히기만 한다.
                raise RuntimeError(
                    f"Telegram admin API HTTP {exc.code}: {description} "
                    f"— TELEGRAM_ADMIN_CHAT_ID 설정 문제입니다. "
                    f"{describe_admin_chat_id(admin_chat_id, os.environ.get('TELEGRAM_CHAT_ID'))}"
                ) from exc
            raise RuntimeError(f"Telegram admin API HTTP {exc.code}: {body}") from exc

    return send


def run(*, sent_path: Path = SENT_FILE, log_path: Path = DELIVERY_LOG,
        notify: bool = False, sender: Callable[[str], object] | None = None,
        expected_sources: object = None,
        pipeline_outcomes: dict[str, str] | None = None,
        pipeline_observation_id: str = "",
        collection_outcome: str | None = None,
        collection_observation_id: str = "",
        build_mode: str | None = None,
        identity_quarantined: int = 0,
        audio_fast_outcome: str | None = None,
        audio_expert_outcome: str | None = None,
        render_smoke_outcome: str | None = None,
        weekly_channel_required: bool | None = None,
        weekly_reports_path: Path | None = None,
        weekly_channel_path: Path | None = None,
        digest_requested: bool = False,
        digest_fallback: bool = False,
        crawl_runs_path: Path = CRAWL_RUNS_FILE,
        safety_state_path: Path | None = None,
        run_url: str = "",
        now: datetime | None = None) -> dict:
    """Process source health and today's quality events; never raises."""
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    state = _read_object(sent_path)
    if state is None:
        return {"ok": False, "saved": False, "due": 0, "sent": False}

    specs = expected_sources if expected_sources is not None else expected_source_specs()
    collection_failed = (collection_outcome is not None and
                         str(collection_outcome).strip().lower() != "success")
    if collection_failed:
        # A crashed collector may leave yesterday's source_yield untouched.
        # Do not count that stale snapshot as a fresh successful observation.
        raw_health = state.get("source_health")
        health = (dict(raw_health) if isinstance(raw_health, Mapping) else
                  {"version": monitor.STATE_VERSION, "sources": {}})
        source_processed = False
    else:
        health, source_processed = monitor.ingest_source_snapshot(
            state.get("source_health"), state.get("source_yield"), specs, now=now)
    state["source_health"] = health
    try:
        import news_bot
        retired_sources = set(getattr(news_bot, "RETIRED_SOURCE_NAMES", set()))
    except Exception:
        retired_sources = set()
    prune_nonactionable_source_state(state, health, specs, retired_sources)

    records = _read_jsonl(log_path)
    today = now.astimezone(KST).date().isoformat()
    quality_signals, quality_scopes = monitor.daily_quality_signals(
        records, today, now=now)
    source_signals = monitor.source_health_signals(health)
    pipeline_signals = monitor.web_pipeline_signals(
        pipeline_outcomes, observation_id=pipeline_observation_id)
    collection_signals = monitor.collection_pipeline_signals(
        collection_outcome, observation_id=collection_observation_id)
    # 빌드가 성공했더라도 degraded 였는지는 따로 말해야 한다 — step outcome 은
    # 성공이라 web_pipeline 신호로는 절대 나타나지 않는다.
    identity_signals = monitor.web_identity_signals(
        build_mode, quarantined_count=identity_quarantined,
        observation_id=pipeline_observation_id)
    audio_signals = monitor.audio_pipeline_signals(
        audio_fast_outcome, audio_expert_outcome,
        observation_id=pipeline_observation_id)
    render_signals = monitor.render_smoke_signals(
        render_smoke_outcome, observation_id=pipeline_observation_id)
    # 주간 판세는 **채널 필요 여부를 넘긴 호출자만** 판정한다. 넘기지 않은
    # 호출자까지 판정하면, 채널을 못 보는 쪽이 '이상 없음'으로 읽어 다른 쪽이
    # 올린 사건을 해소해 버린다 — 같은 scope 를 두 기준이 나눠 쓰면 안 된다.
    weekly_signals: list[monitor.AlertSignal] = []
    weekly_scopes: set[str] = set()
    if weekly_channel_required is not None:
        weekly_signals, weekly_scopes = monitor.weekly_delivery_signals(
            weekly_delivery_snapshot(
                now, channel_required=weekly_channel_required,
                reports_path=weekly_reports_path, channel_path=weekly_channel_path),
            now=now, observation_id=collection_observation_id or pipeline_observation_id)
    # 안전 레인은 켜 둔 크롤에서만 판정한다. 수집 자체가 죽은 회차는 수집 신호가 말한다.
    safety_signals: list[monitor.AlertSignal] = []
    safety_checked = safety_state_path is not None and collection_outcome is not None and not collection_failed
    if safety_checked:
        safety_signals = monitor.safety_lane_signals(
            _read_object(safety_state_path), now=now, observation_id=collection_observation_id)
    signals = (safety_signals + source_signals + quality_signals + pipeline_signals +
               collection_signals + identity_signals + audio_signals +
               render_signals + weekly_signals)
    scopes = set(quality_scopes)
    if source_processed:
        scopes.add("source")
    # Supplying outcomes means the web pipeline was expected and was fully
    # evaluated.  An all-success run has no signal and therefore resolves the
    # previous incident; invocations from crawl/brief checks omit this scope.
    if pipeline_outcomes is not None:
        scopes.add("web_pipeline")
    if collection_outcome is not None:
        scopes.add("collection_pipeline")
    if safety_checked:
        scopes.add("safety_lane")
    # build_mode 를 넘겼다는 것은 빌드가 끝까지 돌아 판정이 가능했다는 뜻이다.
    # ok 로 돌아온 회차는 신호가 없으므로 앞선 degraded 사건이 여기서 해소된다.
    if build_mode is not None:
        scopes.add("web_identity")
    # 오디오 outcome 을 넘겼다는 것은 그 회차에 오디오가 예정돼 있었고 판정이
    # 끝났다는 뜻이다 — 둘 다 성공한 회차는 신호가 없으므로 앞선 누락이 해소된다.
    if audio_fast_outcome is not None or audio_expert_outcome is not None:
        scopes.add("audio_pipeline")
    # 렌더 스모크가 실제로 판정한 회차만 평가한다. 스킵·취소된 회차가 '신호 없음'
    # 으로 읽히면 어제의 화면 고장이 오늘 저절로 '정상'이 된다.
    if str(render_smoke_outcome or "").strip().lower() in monitor.RENDER_SMOKE_JUDGED:
        scopes.add("render_smoke")
    scopes |= weekly_scopes

    # 즉시 갈래만 여기서 보낸다. 나머지도 상태는 갱신되고, 하루 요약이 그 상태와
    # delivery_log 를 읽어 한 통으로 말한다(operational_digest).
    alert_state, due = monitor.evaluate_alerts(
        signals, state.get("operational_alerts"), evaluated_scopes=scopes, now=now,
        immediate_only=True)
    state["operational_alerts"] = alert_state

    notification = {"sent": False, "count": len(due), "error": ""}
    if due:
        # 운영자 문장과 기술 로그를 둘 다 남긴다. 실행 로그는 디버깅용이므로
        # 해시·예외·지문이 사라지면 안 되고, 운영자 메시지에는 그것이 없어야 한다.
        print(monitor.format_admin_alerts(due))
        print(monitor.format_technical_log(due))
        active_sender = sender or (telegram_sender_from_env() if notify else None)
        if active_sender is None:
            reason = "Telegram 환경변수 없음" if notify else "--notify 미지정"
            print(f"[ops-monitor] {reason} — 로그만 남기고 계속")
            if notify:
                notification["error"] = "admin_sender_unavailable"
        else:
            alert_state, notification = monitor.notify_alerts(
                alert_state, due, active_sender, now=now, run_url=run_url)
            state["operational_alerts"] = alert_state
            if notification["sent"]:
                print(f"[ops-monitor] 관리자 알림 {notification['count']}건 발송")
            else:
                print(f"[ops-monitor] 관리자 알림 실패(비치명): {notification['error']}")
                # 설정 오류와 일시 장애를 가른다. 둘 다 warning 으로 찍으면 3시간
                # 마다 같은 줄이 쌓이면서 **고쳐야 낫는 것**과 **기다리면 낫는
                # 것**이 섞이고, 그러면 둘 다 안 읽힌다. 경고는 그대로 두되(알림은
                # 유실되지 않고 다음 회차에 재시도된다) 사유만 나눈다.
                if is_permanent_chat_error(notification["error"]):
                    print(f"::error::관리자 Telegram 알림이 설정 때문에 막혀 있습니다 "
                          f"— 재시도로 낫지 않습니다: {notification['error']}")
                    print("[ops-monitor] 확인: python operational_alerts.py --check-admin-chat")
                else:
                    print(f"::warning::관리자 Telegram 알림 실패: {notification['error']}")
    else:
        print("[ops-monitor] 새로 알릴 즉시 알림 없음")

    digest_result = send_digest_if_due(
        state, records, now=now, requested=digest_requested, fallback=digest_fallback,
        notify=notify, sender=sender, crawl_runs_path=crawl_runs_path)

    saved = _write_object(sent_path, state)
    return {
        "ok": True, "saved": saved, "source_processed": source_processed,
        "signals": len(signals), "due": len(due), "sent": bool(notification["sent"]),
        "notification_error": notification.get("error", ""),
        "digest_sent": digest_result["sent"], "digest_error": digest_result["error"],
        "digest_due": digest_result["due"],
    }


def build_digest_text(state: Mapping, records: list[dict], *, now: datetime,
                      crawl_runs_path: Path = CRAWL_RUNS_FILE,
                      include_dev: bool | None = None) -> str:
    runs = _read_object(crawl_runs_path) or {}
    digest_state = state.get("operational_digest")
    return digest.build_digest(
        records=records, alert_state=state.get("operational_alerts"),
        crawl_slots=runs.get("slots") if isinstance(runs.get("slots"), Mapping) else {},
        since=digest.window_start(digest_state, now), now=now, include_dev=include_dev)


def send_digest_if_due(state: dict, records: list[dict], *, now: datetime,
                       requested: bool, notify: bool, fallback: bool = False,
                       sender: Callable[..., object] | None,
                       crawl_runs_path: Path = CRAWL_RUNS_FILE) -> dict:
    """오늘 요약을 아직 안 보냈으면 보낸다. 실패하면 표시하지 않아 다음 실행이 다시 보낸다."""
    result = {"due": False, "sent": False, "error": ""}
    digest_state = state.get("operational_digest")
    if not digest.digest_due(digest_state, now, requested=requested, fallback=fallback):
        return result
    result["due"] = True
    try:
        text = build_digest_text(state, records, now=now, crawl_runs_path=crawl_runs_path)
    except Exception as exc:  # noqa: BLE001 — 요약이 알림 경로를 죽이면 안 된다
        result["error"] = f"{type(exc).__name__}: {exc}"[:300]
        print(f"::warning::하루 요약을 만들지 못했습니다: {result['error']}")
        return result
    print(text)
    active_sender = sender or (telegram_sender_from_env() if notify else None)
    if active_sender is None:
        print("[ops-monitor] 하루 요약: 발송 경로 없음 — 로그만 남깁니다")
        if notify:
            result["error"] = "admin_sender_unavailable"
        return result
    try:
        response = monitor.call_sender(active_sender, text, silent=True)
        if isinstance(response, Mapping) and response.get("ok") is False:
            raise RuntimeError(str(response.get("description") or "sender returned ok=false"))
    except Exception as exc:  # noqa: BLE001
        result["error"] = f"{type(exc).__name__}: {exc}"[:300]
        print(f"::warning::하루 요약 발송 실패(다음 실행이 다시 보냅니다): {result['error']}")
        return result
    local = now.astimezone(KST)
    state["operational_digest"] = {
        "last_sent_date": local.date().isoformat(),
        "last_sent_at": now.astimezone(timezone.utc).isoformat(timespec="seconds"),
    }
    result["sent"] = True
    print("[ops-monitor] 하루 요약 발송")
    return result


def check_admin_chat() -> int:
    """관리자 채팅이 닿는지 **메시지를 보내지 않고** 확인한다.

    `getChat` 은 읽기 전용이라 시험 삼아 눌러도 상대에게 아무것도 안 간다.
    시크릿을 바꾼 뒤 다음 크롤(최대 3시간)을 기다려야 맞았는지 아는 구조였는데,
    그 왕복이 길어서 설정 오류가 오래 산다.
    """
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    admin_chat_id = os.environ.get("TELEGRAM_ADMIN_CHAT_ID")
    if not token:
        print("TELEGRAM_BOT_TOKEN 이 없습니다.")
        return 1
    if not admin_chat_id:
        print("TELEGRAM_ADMIN_CHAT_ID 가 없습니다 — 관리자 알림은 로그만 남습니다.")
        return 1

    request = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/getChat?"
        + urllib.parse.urlencode({"chat_id": admin_chat_id}))
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            payload = json.loads(response.read())
    except urllib.error.HTTPError as exc:
        payload = json.loads(exc.read().decode("utf-8", errors="replace") or "{}")
    except (urllib.error.URLError, OSError, json.JSONDecodeError) as exc:
        print(f"확인 실패(네트워크): {type(exc).__name__}: {exc}")
        return 1

    if payload.get("ok"):
        chat = payload.get("result") or {}
        # 방 이름까지만 적는다 — ID 는 로그에 남기지 않는다.
        label = chat.get("title") or chat.get("username") or chat.get("first_name") or "이름 없음"
        print(f"관리자 채팅 확인됨: {chat.get('type', '?')} · {label}")
        return 0

    description = payload.get("description") or "알 수 없는 오류"
    print(f"관리자 채팅에 닿지 못했습니다: {description}")
    print(describe_admin_chat_id(admin_chat_id, os.environ.get("TELEGRAM_CHAT_ID")))
    return 1


def _int_or_zero(value: object) -> int:
    try:
        return max(0, int(str(value).strip() or 0))
    except (TypeError, ValueError):
        return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="수집원 상태·품질 이상 관리자 알림")
    parser.add_argument("--notify", action="store_true",
                        help="Telegram 환경변수가 있으면 관리자에게 묶어서 발송")
    parser.add_argument("--check-admin-chat", action="store_true",
                        help="관리자 채팅이 닿는지만 확인한다(메시지를 보내지 않음)")
    parser.add_argument("--digest", action="store_true",
                        help="오늘 하루 요약을 아직 안 보냈으면 이 실행에서 보낸다"
                             "(아침 브리핑 워크플로의 마지막 알림 단계가 넘긴다)")
    parser.add_argument("--digest-preview", action="store_true",
                        help="지금 파일로 하루 요약을 만들어 출력만 한다(발송·저장 없음)")
    parser.add_argument("--sent", type=Path, default=SENT_FILE)
    parser.add_argument("--delivery-log", type=Path, default=DELIVERY_LOG)
    parser.add_argument("--web-build-outcome",
                        choices=("success", "failure", "cancelled", "skipped"))
    parser.add_argument("--data-gate-outcome",
                        choices=("success", "failure", "cancelled", "skipped"))
    parser.add_argument("--web-deploy-outcome",
                        choices=("success", "failure", "cancelled", "skipped"))
    parser.add_argument("--pipeline-observation-id", default="",
                        help="재시도 중복을 막는 GitHub workflow run 식별자")
    parser.add_argument("--collect-outcome",
                        choices=("success", "failure", "cancelled", "skipped"))
    parser.add_argument("--collection-observation-id", default="",
                        help="수집 step 재시도 중복을 막는 workflow run 식별자")
    # build_data 가 끝까지 돈 회차의 '결과 온전함'. step outcome 과 다른 축이다 —
    # 성공한 빌드도 degraded 일 수 있고, 그 사실은 여기 말고는 나올 곳이 없다.
    # choices 를 쓰지 않는다. 워크플로는 빌드가 스킵·실패한 회차에도 이 값을
    # 넘기는데(`steps.web-build.outputs.build_mode` 는 그때 빈 문자열이다),
    # choices 면 거기서 argparse 가 죽어 **알림 스텝 전체가 사라진다**.
    parser.add_argument("--build-mode", default="",
                        help="web/build_data.py 가 보고한 build_mode (ok|degraded, 미측정이면 빈 값)")
    # 같은 이유로 type=int 를 쓰지 않는다 — 빈 값 하나에 알림이 통째로 죽는다.
    parser.add_argument("--identity-quarantined", default="0",
                        help="fallback ID 로 격리된 이슈 클러스터 수")
    # 오디오는 부가 기능이라 스텝이 실패를 삼킨다(`|| echo`). 그래서 step outcome
    # 이 아니라 **스크립트별 종료 코드**를 워크플로가 직접 넘긴다 — 삼킨 실패를
    # 알림까지 실어 나르는 유일한 경로다. choices 를 쓰지 않는 이유는 build-mode
    # 와 같다: 오디오가 스킵된 회차의 빈 값에 알림 스텝이 통째로 죽으면 안 된다.
    parser.add_argument("--audio-fast-outcome", default="",
                        help="audio_brief.py 종료 결과 "
                             "(success|delivery_failed|failure, 미실행이면 빈 값)")
    parser.add_argument("--audio-expert-outcome", default="",
                        help="expert_audio_brief.py 종료 결과 "
                             "(success|delivery_failed|failure, 미실행이면 빈 값)")
    # 라이브 화면 검증 스텝의 outcome. 같은 이유로 choices 를 쓰지 않는다 — 그
    # 스텝이 안 돈 회차의 빈 값에 알림 스텝이 통째로 죽으면 안 된다.
    parser.add_argument("--render-smoke-outcome", default="",
                        help="render_smoke.mjs 스텝 outcome "
                             "(success|failure|skipped|cancelled, 미실행이면 빈 값)")
    args = parser.parse_args()
    if args.check_admin_chat:
        return check_admin_chat()
    if args.digest_preview:
        state = _read_object(args.sent) or {}
        now = datetime.now(timezone.utc)
        print(build_digest_text(state, _read_jsonl(args.delivery_log), now=now))
        return 0
    # 주간 판세 판정은 **이 값을 넘긴 호출자만** 한다. CHANNEL_REQUIRED 를 세운
    # 워크플로 스텝은 "나는 채널까지 볼 수 있다"고 말한 것이고, 안 세운 스텝은
    # 판정에서 빠진다 — 기준이 다른 둘이 같은 scope 를 나눠 쓰면 한쪽이 올린
    # 사건을 다른 쪽이 '이상 없음'으로 해소한다.
    weekly_channel_required = None
    if "CHANNEL_REQUIRED" in os.environ:
        weekly_channel_required = os.environ["CHANNEL_REQUIRED"].strip().lower() == "true"
    pipeline_outcomes = None
    raw_outcomes = {
        "web_build": args.web_build_outcome,
        "data_gate": args.data_gate_outcome,
        "web_deploy": args.web_deploy_outcome,
    }
    if any(value is not None for value in raw_outcomes.values()):
        pipeline_outcomes = {
            key: value or "missing" for key, value in raw_outcomes.items()}
    try:
        result = run(
            sent_path=args.sent, log_path=args.delivery_log, notify=args.notify,
            pipeline_outcomes=pipeline_outcomes,
            pipeline_observation_id=args.pipeline_observation_id,
            collection_outcome=args.collect_outcome,
            collection_observation_id=args.collection_observation_id,
            build_mode=(args.build_mode.strip() or None),
            identity_quarantined=_int_or_zero(args.identity_quarantined),
            audio_fast_outcome=(args.audio_fast_outcome.strip() or None),
            audio_expert_outcome=(args.audio_expert_outcome.strip() or None),
            render_smoke_outcome=(args.render_smoke_outcome.strip() or None),
            weekly_channel_required=weekly_channel_required,
            # 안전 레인을 돌린 크롤만 이 값을 세운다(crawl.yml). 꺼 두면 판정하지 않는다.
            safety_state_path=(ROOT / "safety_state.json"
                               if os.environ.get("SAFETY_LANE", "off").strip().lower() != "off" else None),
            digest_requested=args.digest,
            # 아침 브리핑 실행이 빠진 날은 대체 시각 뒤 첫 실행이 대신 보낸다.
            digest_fallback=True,
            run_url=run_url_from_env(),
        )
    except Exception as exc:  # monitoring must never make collection/deploy red
        print(f"[ops-monitor] 예상하지 못한 실패(비치명): {type(exc).__name__}: {exc}")
        print(f"::warning::운영 모니터 자체 오류: {type(exc).__name__}: {exc}")
        return 1
    if not result.get("ok") or not result.get("saved"):
        print("::warning::운영 모니터 상태를 저장하지 못했습니다.")
        return 1
    if args.notify and result.get("due") and not result.get("sent"):
        print(f"::warning::관리자 경고 {result['due']}건이 미발송 상태로 남았습니다.")
        return 2
    if args.notify and result.get("digest_due") and not result.get("digest_sent"):
        print("::warning::하루 요약이 미발송 상태로 남았습니다 — 다음 실행이 다시 보냅니다.")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
