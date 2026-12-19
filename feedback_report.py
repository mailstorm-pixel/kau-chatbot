# -*- coding: utf-8 -*-
"""👍👎 기록(data/feedback.jsonl) 보기. 틀린 답(👎)을 시험지 초안으로 뽑는다. AI 안 부름(0원).

  python feedback_report.py            요약과 👎 목록
  python feedback_report.py --export   👎 질문을 eval2/questions_feedback.json 초안으로 저장
                                       (정답 공지 post_ids·기대 문구는 사람이 채워야 시험지로 쓸 수 있다)
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
LOG = os.path.join(ROOT, "data", "feedback.jsonl")
if not os.path.exists(LOG):
    sys.exit("아직 기록이 없어요.")
rows = [json.loads(l) for l in open(LOG, encoding="utf-8") if l.strip()]
up = [r for r in rows if r["rating"] == "up"]
down = [r for r in rows if r["rating"] == "down"]
print(f"전체 {len(rows)}개: 👍 {len(up)} / 👎 {len(down)}")
for r in down:
    print(f"\n[{r['time']}] Q: {r['question']}\n  의견: {r.get('comment') or '-'}\n  답: {r['answer'][:200].replace(chr(10), ' ')}\n  근거: {r.get('sources')}")
if "--export" in sys.argv and down:
    out = os.path.join(ROOT, "eval2", "questions_feedback.json")
    Q = [{"id": f"FB{i:03d}", "type": "FB", "question": r["question"], "expect": r.get("comment") or "(사람이 채우기)",
          "post_ids": [], "need": 1, "mode": "answer", "forbid": "", "wrong_answer": r["answer"][:600]} for i, r in enumerate(down, 1)]
    json.dump({"today": "", "note": "👎 피드백에서 뽑은 초안 — post_ids·expect 를 채우고 today 를 정할 것", "questions": Q},
              open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("\n저장:", out)
