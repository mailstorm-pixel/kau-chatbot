# -*- coding: utf-8 -*-
"""새 시험(eval2) 실행. 사용: python eval2/run_eval2.py --yes   (질문당 약 2.5원)"""
import json, os, sys, time, concurrent.futures as cf
from datetime import date, datetime
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, "eval"))
import chat, grade
data = json.load(open(os.path.join(HERE, "questions2.json"), encoding="utf-8"))
today = date.fromisoformat(data["today"]); qs = data["questions"]
if "--yes" not in sys.argv: sys.exit(f"{len(qs)}문제, 약 {len(qs)*2.6:.0f}원. 실행하려면 --yes")
def one(q):
    r = chat.answer(q["question"], today=today); r["id"] = q["id"]; return r
t0 = time.time()
with cf.ThreadPoolExecutor(4) as ex: res = list(ex.map(one, qs))
out = os.path.join(HERE, "results"); os.makedirs(out, exist_ok=True)
path = os.path.join(out, f"chat2_{datetime.now():%Y%m%d_%H%M}.jsonl")
with open(path, "w", encoding="utf-8") as f:
    for r in res: f.write(json.dumps(r, ensure_ascii=False) + "\n")
print("saved", path, f"{time.time()-t0:.0f}s", "원", round(sum((r.get('usage') or {}).get('cost_krw',0) for r in res),1))
