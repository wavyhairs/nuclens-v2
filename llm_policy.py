"""Central task policy for production Gemini calls.

This module deliberately contains no domain imports.  A policy entry describes the
task's model and reasoning contract; it does not own quota, retries, prompts, or
failure fallbacks.  The initial policy is a request-body no-op: every production
task leaves thinking unspecified and keeps explicit caller sampling.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Callable

import gemini_client

SIMPLE_EXTRACT = "SIMPLE_EXTRACT"
BULK_CURATION = "BULK_CURATION"
IDENTITY_REVIEW = "IDENTITY_REVIEW"
CONTEXT_SYNTHESIS = "CONTEXT_SYNTHESIS"
NARRATIVE_GENERATION = "NARRATIVE_GENERATION"
FINAL_SEMANTIC_VERIFY = "FINAL_SEMANTIC_VERIFY"


@dataclass(frozen=True)
class TaskProfile:
    task: str
    model_resolver: Callable[[], str]
    thinking_level: str | None = None
    sampling_mode: str = "explicit"
    strict_reasoning: bool = False
    activation: str = "IMPLEMENTED_BUT_NOT_ACTIVATED"

    def model(self) -> str:
        return self.model_resolver()

    def reasoning_kwargs(self) -> dict[str, str]:
        """Only emit a keyword when a level is explicitly activated."""
        if self.thinking_level is None:
            return {}
        return {"thinking_level": self.thinking_level}


def _main_model() -> str:
    return gemini_client.MODEL or "gemini-3.1-flash-lite"


def _synthesis_model() -> str:
    return gemini_client.synthesis_model()


def _review_model() -> str:
    return gemini_client._resolve(
        "GEMINI_REVIEW_MODEL", "gemini-3.5-flash-lite") or "gemini-3.5-flash-lite"


def _insight_model() -> str:
    return gemini_client._resolve(
        "GEMINI_INSIGHT_MODEL", "gemini-3.5-flash-lite") or "gemini-3.5-flash-lite"


def _script_model() -> str:
    return gemini_client._resolve(
        "GEMINI_SCRIPT_MODEL", "gemini-3.5-flash-lite") or "gemini-3.5-flash-lite"


def _card_narrator_model() -> str:
    """카드 편집 데스크. **무엇을 말할지** 고르는 자리라 한 단 위를 쓴다."""
    return gemini_client._resolve(
        "CARD_EDITORIAL_NARRATOR_MODEL", _synthesis_model()) or _synthesis_model()


def _card_writer_model() -> str:
    """카드 카피라이터. Narrator 가 고른 것을 규격에 맞게 적는 자리다.

    예전 스토리 카드는 `gemini-3-flash-preview` 를 기본값으로 박아 뒀는데,
    그 선택의 근거는 워크플로 주석의 "로컬 실측에서 기본 flash-lite 가 표지
    제목 길이로 세 번 연속 걸렸다" 한 줄뿐이었다. 길이 문제는 모델을 올려
    푸는 문제가 아니라 재시도에 실패 사유를 돌려주면 되는 문제다(일일 카드는
    그렇게 한다). 카드 기본선(`CARDS_GEMINI_MODEL` → `GEMINI_MODEL`)으로
    되돌린다.
    """
    return gemini_client._resolve(
        "CARD_WRITER_MODEL",
        gemini_client._resolve("CARDS_GEMINI_MODEL", _main_model()) or _main_model(),
    ) or _main_model()


def _verify_model() -> str:
    # Independent selection is available for offline Semantic Gold evaluation.
    # The unset production default remains the current curation model.
    return gemini_client._resolve("GEMINI_VERIFY_MODEL", _main_model()) or _main_model()


def _summary_verify_model() -> str:
    """요약 사실검사. 요약을 쓴 모델(3.1 버킷)과 **다른** 버킷을 쓴다.

    2026-09-24~10-02 실측: 검사가 요약과 같은 3.1 버킷을 나눠 써서 하루 240~360회
    가운데 검사가 200회 안팎을 차지했다. 그 사이 3.5-flash-lite 버킷은 64~76회만
    썼다. 검사 설계의 전제가 "요약이 한도에 밀리면 안 된다"였으니 버킷을 가른다.

    덤으로 요약과 검사를 다른 모델이 맡는다. 같은 모델은 같은 빈칸을 같은 추측으로
    메운다 — 원문에 없는 '제12차'를 요약이 적고 검사도 그럴듯하게 넘기는 식이다.
    """
    return gemini_client._resolve(
        "GEMINI_SUMMARY_VERIFY_MODEL", "gemini-3.5-flash-lite") or "gemini-3.5-flash-lite"


def _curation_repair_model() -> str:
    """사실검사 모순을 받은 요약의 재생성. 요약(3.1)이 아니라 한 단 위 버킷을 쓴다.

    카드 편집 데스크와 같은 이유다 — 같은 모델에 같은 입력을 다시 주면 같은
    추측이 돌아오기 쉽다. 재생성은 하루 10~20건이라 3.5 버킷(64~76회/일)에
    더해도 한도와 멀다.
    """
    return gemini_client._resolve(
        "GEMINI_CURATION_REPAIR_MODEL", "gemini-3.5-flash-lite") or "gemini-3.5-flash-lite"


def _entry(task: str, resolver: Callable[[], str], *, strict: bool = False) -> TaskProfile:
    return TaskProfile(task=task, model_resolver=resolver, strict_reasoning=strict)


_PROFILES: dict[str, TaskProfile] = {
    "curation": _entry(BULK_CURATION, _main_model),
    # 사실검사가 모순으로 판정한 요약만 1건씩 다시 쓴다(news_bot.repair_contradicted_summaries).
    "curation_verify_repair": _entry(BULK_CURATION, _curation_repair_model),
    "issue_review": _entry(IDENTITY_REVIEW, _review_model),
    # 장기 스토리 판정. `issue_review` 와 **같은 과제가 아니다** — 저쪽은
    # "같은 사건인가", 이쪽은 "같은 이야기의 다른 단계인가"를 묻는다.
    # 모델 버킷은 같이 쓴다(둘 다 짧은 판정 한 줄).
    "thread_judge": _entry(IDENTITY_REVIEW, _review_model),
    "keei_match": _entry(IDENTITY_REVIEW, _main_model),
    # 요약 사실검증(경고 모드). 요약과 다른 버킷(기본 3.5-flash-lite)을 쓴다 —
    # `_summary_verify_model` 의 근거. 추론은 켜지 않는다: 측정에서 레벨은 결과를
    # 바꾸지 않았고 high 는 한 건에 생각 6.3만 토큰까지 폭주했다.
    "summary_verify": _entry(FINAL_SEMANTIC_VERIFY, _summary_verify_model),
    "dedup": _entry(IDENTITY_REVIEW, _main_model),
    "dedup_final": _entry(IDENTITY_REVIEW, _main_model),
    # 오늘 후보 ↔ 최근 발송분 같은-사건 대조 (dedup.cross_day_repeats). 하루 1~2회
    # 호출이라 품질 버킷을 쓴다 — 2026-09-25 replay(21일·손 라벨 47쌍)에서 3.1 은
    # 지우면 안 될 쌍 5/19 를, 3.5 는 2/19 를 지웠다.
    "dedup_cross_day": _entry(IDENTITY_REVIEW, _synthesis_model),
    "issue_insight": _entry(CONTEXT_SYNTHESIS, _insight_model),
    "daily_brief": _entry(CONTEXT_SYNTHESIS, _main_model),
    "daily_brief_implication": _entry(CONTEXT_SYNTHESIS, _synthesis_model),
    "daily_brief_report": _entry(CONTEXT_SYNTHESIS, _synthesis_model),
    "trend_insights": _entry(CONTEXT_SYNTHESIS, _synthesis_model),
    "weekly_bot": _entry(CONTEXT_SYNTHESIS, _synthesis_model),
    "daily_lead": _entry(NARRATIVE_GENERATION, _synthesis_model),
    # 이슈 카드의 표시 제목. **신원이 아니다** — `issue.title` 은 그대로 두고
    # 화면이 읽을 칸을 따로 만든다(`issue_headline` 의 docstring).
    "issue_headline": _entry(NARRATIVE_GENERATION, _synthesis_model),
    "audio_brief": _entry(NARRATIVE_GENERATION, _script_model),
    # 카드뉴스. 네 자리로 나눈 이유는 **하는 일이 다르기** 때문이다.
    #
    #   card_editorial_narrator  무엇을 말할 것인가 (편집 판단)
    #   card_writer              그것을 어떻게 적을 것인가 (카피)
    #   card_daily_writer        스토리 없는 날 — 위 둘을 한 응답에서
    #   card_writer_repair       걸린 곳만 다시 (재해석 금지)
    #
    # 스토리가 없는 날까지 호출을 둘로 늘리지 않는다. 그런 날은 편집 판단의
    # 재료가 오늘치 3건뿐이라 한 응답 안에서 판단과 카피를 같이 받아도
    # 맥락이 끊기지 않는다.
    "card_editorial_narrator": _entry(CONTEXT_SYNTHESIS, _card_narrator_model),
    "card_writer": _entry(NARRATIVE_GENERATION, _card_writer_model),
    "card_daily_writer": _entry(NARRATIVE_GENERATION, _card_writer_model),
    "card_writer_repair": _entry(NARRATIVE_GENERATION, _card_writer_model),
    "pubs_translate": _entry(SIMPLE_EXTRACT, _main_model),
    "expert_dossiers": _entry(SIMPLE_EXTRACT, _main_model),
    # 국내·해외 선정분이 **같은 발표**인지 — 하루 한 번, 제목·요약만 보는 판정.
    "expert_cross_region": _entry(SIMPLE_EXTRACT, _main_model),
    "expert_plan": _entry(CONTEXT_SYNTHESIS, _synthesis_model),
    "expert_script": _entry(NARRATIVE_GENERATION, _synthesis_model),
    "expert_repair": _entry(NARRATIVE_GENERATION, _synthesis_model),
    "expert_reorder": _entry(NARRATIVE_GENERATION, _synthesis_model),
    "expert_intro_repair": _entry(NARRATIVE_GENERATION, _synthesis_model),
    "expert_verify": _entry(FINAL_SEMANTIC_VERIFY, _verify_model, strict=True),
    "fast_verify": _entry(FINAL_SEMANTIC_VERIFY, _verify_model, strict=True),
    "fast_semantic_repair": _entry(NARRATIVE_GENERATION, _script_model),
    # 그림자 하루치 순위(shadow_rank). 발송을 바꾸지 않는 기록용 — 큐레이션과 **같은
    # 버킷**을 쓴다. 비교 대상이 큐레이션 등급이라 모델이 다르면 무엇을 잰 건지 모른다.
    "shadow_rank": _entry(CONTEXT_SYNTHESIS, _main_model),
    "shadow_rank_reask": _entry(BULK_CURATION, _main_model),
    # 재발송 그림자 판정(repeat_shadow). 발송 불변 기록용. 비교 대상인 현행
    # `dedup_cross_day` 와 **같은 버킷**을 쓴다 — 모델이 다르면 무엇이 나아졌는지 모른다.
    "repeat_shadow": _entry(IDENTITY_REVIEW, _synthesis_model),
    # 해외 AI 레인 판정(ai_lane). 메인 큐레이션과 **다른 질문**(원전의 AI 활용인가)이라
    # 프롬프트·캐시가 따로지만, 하루 몇 회의 짧은 분류라 같은 기본 버킷을 쓴다.
    "ai_lane_judge": _entry(BULK_CURATION, _main_model),
    # 신규원전 공론화 레인 판정(deliberation_lane). 질문이 다르고(이 공론화 기사인가, 재현율 우선)
    # 프롬프트·상태가 따로지만, 짧은 분류라 같은 기본 버킷을 쓴다.
    "deliberation_judge": _entry(BULK_CURATION, _main_model),
    # 산업·원자력안전 레인 판정(safety_lane). 하루 요청 상한은 safety_pipeline.DAILY_REQUESTS 가 건다.
    "safety_judge": _entry(BULK_CURATION, _main_model),
}


def _canonical_name(name: str) -> str:
    for prefix in (
        "expert_verify_after_repair", "expert_verify", "expert_dossiers",
        "expert_script_retry", "expert_script", "expert_intro_repair",
        "expert_repair", "expert_reorder", "expert_cross_region",
    ):
        if name.startswith(prefix):
            return "expert_script" if prefix == "expert_script_retry" else prefix.replace(
                "expert_verify_after_repair", "expert_verify")
    return name


def profile(name: str) -> TaskProfile:
    canonical = _canonical_name(name)
    try:
        return _PROFILES[canonical]
    except KeyError as exc:
        raise KeyError(f"등록되지 않은 LLM task profile: {name}") from exc


def generation_policy_fingerprint(task_profile: TaskProfile, prompt_version: int | str) -> str:
    effective = (f"level:{task_profile.thinking_level}"
                 if task_profile.thinking_level is not None else "unspecified")
    raw = "|".join((task_profile.model(), effective,
                    task_profile.sampling_mode, str(prompt_version)))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


# reasoning 결정을 묶어 둘 계약 지문.
#
# `generation_policy_fingerprint()` 로는 부족하다. 그건 model/thinking/sampling/
# prompt_version 네 개만 본다 — parser 나 response schema 가 바뀌어도, batch 크기가
# 바뀌어도 값이 그대로다. 그러면 "이 설정은 검증됐다"는 판정이 검증한 적 없는 계약
# 위에서 조용히 계속 유효해 보인다.
#
# 필드를 하나라도 빠뜨리면 지문을 만들지 않는다. 부분 계약으로 만든 지문은 없는
# 것보다 나쁘다 — 빠진 축이 바뀌어도 같은 값이 나오므로 안전하다고 착각하게 된다.
CONTRACT_FIELDS = (
    "profile",
    "resolved_model",
    # 이름이 아니라 **실제 직렬화된 값**이어야 한다. 상수 "unspecified" 를 적으면
    # 3.1 의 explicit OFF 와 3.5 의 필드 생략이 같은 지문이 된다(tools/observed_baseline.py).
    "observed_baseline_thinking",
    "system_prompt_sha",
    "user_builder_sha",
    "response_schema_sha",
    "temperature",
    "max_output_tokens",
    "timeout",
    "retries",
    "batch_size",
    "split_budget",
    "parser_sha",
    "normalizer_sha",
)


def production_contract_fingerprint(contract: dict[str, object]) -> str:
    missing = [field for field in CONTRACT_FIELDS if field not in contract]
    if missing:
        raise KeyError(
            "production contract fingerprint needs every field; missing: "
            + ", ".join(missing))
    if str(contract["observed_baseline_thinking"]) in {"unspecified", "none", ""}:
        raise ValueError(
            "observed_baseline_thinking must be the serialized value "
            "(absent / budget:N / level:X), not an abstract name")
    raw = "|".join(f"{field}={contract[field]!r}" for field in CONTRACT_FIELDS)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def production_policy_snapshot() -> dict[str, dict[str, object]]:
    return {
        name: {
            "task": item.task,
            "model": item.model(),
            "thinking": item.thinking_level,
            "sampling_mode": item.sampling_mode,
            "strict_reasoning": item.strict_reasoning,
            "activation": item.activation,
        }
        for name, item in sorted(_PROFILES.items())
    }
