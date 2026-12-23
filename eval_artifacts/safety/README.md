# 안전 레인 정답표

`gold.jsonl` 192건. 2026-11-25~12-22 기사 제목을 Claude 가 읽고 붙인 판정이다(사람 검수 아님).

- `in_scope` — true / false / `"either"`(기준만으로는 갈리는 기사, 범위 채점에서 뺀다)
- `zone`·`field` — safety_lane 의 값과 같다. `event` 는 같은 사건 번호(0 = 번호 없음)
- 모든 줄이 프리필터를 통과한 제목이다. 프리필터 자체의 놓침은 여기서 재지 않는다.
- 제목만 있고 본문이 없다. 운영은 본문을 함께 보므로 이 점수보다 나을 수 있다.

채점: Actions 「Safety lane eval」 → `tools/safety_eval.py`.
