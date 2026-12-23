"""시험용 — 사건 10개의 기사 본문을 읽고 설명과 종합을 써 본다. 본문은 저장하지 않는다."""
import json, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import article_body, gemini_client, llm_policy  # noqa: E401,E402
import safety_lane as lane  # noqa: E402

SYSTEM = """너는 산업안전·원자력안전 담당자에게 사건을 설명하는 편집자다. 사건마다 여러 매체의 기사 본문을 읽고, 기사를 열어 보지 않아도 무슨 일이 있었는지 알 수 있게 한국어로 정리한다.

[규칙]
- 주어진 본문에 있는 내용만 쓴다. 추측·일반 상식·교훈·평가를 더하지 않는다. 본문에 없는 것은 unknown 에 적거나 쓰지 않는다.
- 문장을 베끼지 말고 새로 쓴다. 쉬운 말로, 「~했다」체로 쓴다. 한 문장에 한 가지 내용.
- 숫자·날짜·회사 이름은 본문 그대로. 사망자 수처럼 시간이 지나며 바뀐 값은 가장 늦은 보도를 쓴다.
- 사람 이름은 쓰지 않는다(「60대 작업자」, 「회사 대표」처럼 쓴다).
- 기사가 다른 사건을 함께 다루면 이 사건 부분만 쓴다.

[사건마다 쓰는 것]
lede: 목록에 붙일 설명 1~2문장(120자 이내). 제목을 되풀이하지 말고 무엇을 하다가 어떻게 됐는지 쓴다.
story: 무슨 일이 있었나. 3~5문장. 언제·어디서·무슨 작업 중에·어떻게 났고, 피해와 그 뒤의 조치까지. 본문에 있는 것만.
common: 두 기사 이상이 함께 전한 핵심 사실. [{"text":"","src":[기사 번호들]}] 최대 4개. story 에 없는 내용을 먼저 쓴다. 기사가 1건이면 빈 배열.
extra: 한 기사만 전한 중요한 추가 내용. [{"text":"","src":[번호]}] 최대 4개. 기사가 1건이면 빈 배열.
differs: 기사끼리 말이 다른 것(사망자 수·원인·시각 등). [{"text":"무엇이 어떻게 다른지","src":[번호들]}] 없으면 빈 배열. 단순히 나중에 늘어난 수는 넣지 않는다.
progress: 날짜마다 새로 일어난 일. [{"date":"MM-DD","text":""}] 오래된 것부터 최대 6개. 보도일이 아니라 그 일이 일어난 날.
unknown: 기사들이 아직 확인되지 않았다고 밝힌 것. 최대 3개. 없으면 빈 배열.

[출력] JSON 하나만: {"items":[{"idx":0,"lede":"","story":"","common":[],"extra":[],"differs":[],"progress":[],"unknown":[]}]}"""


def main():
    events = json.loads(Path("eval_artifacts/safety/digest_trial.json").read_text(encoding="utf-8"))
    arts = [a for e in events for a in e["articles"]]
    bodies, stats = article_body.fetch_bodies(arts, max_fetch=100)
    print("본문", stats)
    profile = llm_policy.profile("safety_judge")
    out = []
    for start in range(0, len(events), 3):
        chunk, blocks = events[start:start + 3], []
        for idx, event in enumerate(chunk):
            event["read"] = [dict(a) for a in event["articles"] if bodies.get(a["hash"])]
            texts = "\n\n".join(f"({n}) {a['publisher']} · {a['pub'][:10]} 보도\n제목: {a['title']}\n본문: {bodies[a['hash']][:1800]}"
                                for n, a in enumerate(event["read"], 1))
            blocks.append(f"=== 사건 {idx} · {event['key']} ===\n{texts}")
        if start:
            time.sleep(30)
        try:
            got = gemini_client.call_json(SYSTEM, "\n\n".join(blocks), temperature=0.1, max_output_tokens=12000, retries=1,
                                          model=profile.model(), label="safety_judge", **profile.reasoning_kwargs())
        except Exception as exc:  # noqa: BLE001
            print("실패", start, type(exc).__name__, str(exc)[:200]); got = {}
        items = got.get("items", []) if isinstance(got, dict) else got
        for item in items:
            event = chunk[int(str(item["idx"]).strip("[]"))]
            out.append({"key": event["key"], "total": event["total"], "outlets": event["outlets"],
                        "read": [{k: a.get(k) for k in ("publisher", "pub", "title")} for a in event["read"]], **item})
    Path("safety_eval.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("사건", len(out))


main()
