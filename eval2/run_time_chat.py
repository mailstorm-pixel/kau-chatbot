# -*- coding: utf-8 -*-
"""시간 표현 질문 몇 개를 실제 AI 답까지 돌려 본다 (질문당 약 2.5원). 사용: python eval2/run_time_chat.py T01 T08 ..."""
import json, os, sys
from datetime import date
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.dirname(HERE))
import chat
d = json.load(open(os.path.join(HERE, "questions_time.json"), encoding="utf-8"))
today = date.fromisoformat(d["today"]); ids = sys.argv[1:]
for q in d["questions"]:
    if q["id"] in ids:
        r = chat.answer(q["q"], today=today)
        print(f'\n## {q["id"]} {q["q"]}  (기대 {q["exp"]})\n{r["answer"]}\n  출처: {[s["title"][:25] for s in r["sources"]]}  {(r["usage"] or {}).get("cost_krw")}원')
