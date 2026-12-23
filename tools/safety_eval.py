"""안전 레인 판정을 정답표(eval_artifacts/safety/gold.jsonl)로 채점한다.

    python tools/safety_eval.py --max-requests 22 --out safety_eval.json

운영과 같은 함수(safety_lane.judge)를 쓴다. 정답표에는 제목만 있으므로 본문 없이 묻는다 — 운영보다 불리한
조건이다. Gemini 무료 한도를 쓰므로 요청 수를 반드시 정해 준다. 「either」는 사람도 갈리는 기사라 범위 채점에서 뺀다.
"""
from __future__ import annotations

import argparse
import json
import random
import sys
from collections import defaultdict
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

import safety_lane as lane  # noqa: E402

GOLD = BASE / "eval_artifacts" / "safety" / "gold.jsonl"


def load_gold() -> list[dict]:
    return [json.loads(line) for line in GOLD.read_text(encoding="utf-8").splitlines() if line.strip()]


def field_ok(gold: str, got: str) -> bool:
    return gold == got or (gold == "both" and got in lane.FIELDS)


def score(rows: list[dict], verdicts: list[dict | None]) -> dict:
    pairs = [(g, v) for g, v in zip(rows, verdicts) if v is not None]
    hard = [(g, v) for g, v in pairs if g["in_scope"] != "either"]
    tp = [(g, v) for g, v in hard if g["in_scope"] and v["in_scope"]]
    fp = [g for g, v in hard if not g["in_scope"] and v["in_scope"]]
    fn = [(g, v) for g, v in hard if g["in_scope"] and not v["in_scope"]]
    nuclear = [(g, v) for g, v in hard if g["in_scope"] and g["zone"] == "nuclear"]
    zones = [(g, v) for g, v in tp if g["zone"] == v["zone"]]
    fields = [(g, v) for g, v in tp if field_ok(g["field"], v["field"])]
    by_key = defaultdict(set)
    for g, v in pairs:
        if v["in_scope"] and g["event"]:
            by_key[lane.event_key_norm(v["event_key"])].add(g["event"])
    share = lambda a, b: round(len(a) / len(b), 3) if b else None  # noqa: E731
    return {
        "judged": len(pairs), "unjudged": len(rows) - len(pairs),
        "precision": round(len(tp) / (len(tp) + len(fp)), 3) if tp or fp else None,
        "recall": round(len(tp) / (len(tp) + len(fn)), 3) if tp or fn else None,
        "nuclear_missed": [g["title"] for g, v in nuclear if not v["in_scope"]], "nuclear_total": len(nuclear),
        "zone_accuracy": share(zones, tp), "field_accuracy": share(fields, tp),
        "merged_events": {k: sorted(v) for k, v in by_key.items() if len(v) > 1},
        "wrong_in": [g["title"] for g in fp],
        "wrong_out": [[g["title"], v["exclude_reason"]] for g, v in fn],
        "wrong_zone": [[g["title"], g["zone"], v["zone"]] for g, v in tp if g["zone"] != v["zone"]],
        "wrong_field": [[g["title"], g["field"], v["field"]] for g, v in tp if not field_ok(g["field"], v["field"])],
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--max-requests", type=int, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    rows = load_gold()
    random.Random(3).shuffle(rows)
    rows.sort(key=lambda r: not r.get("live"))  # 운영에서 틀렸던 것부터 — 요청 수를 줄여도 늘 다시 본다
    rows = rows[: args.max_requests * lane.BATCH_SIZE]
    left = [args.max_requests]

    def spend() -> bool:
        left[0] -= 1
        return left[0] >= 0

    verdicts = lane.judge(rows, on_call=spend)
    result = score(rows, verdicts)
    args.out.write_text(json.dumps({"score": result, "rows": [{**g, "verdict": v} for g, v in zip(rows, verdicts)]},
                                   ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
