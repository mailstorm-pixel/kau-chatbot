# -*- coding: utf-8 -*-
"""새 시험(eval2) 실행. 사용: python eval2/run_eval2.py --yes [--set questions3.json --tag e3_new]   (질문당 약 2.5원)"""
import json, os, sys, time, concurrent.futures as cf
from datetime import date, datetime
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, "eval"))
import chat, grade
def _arg(name, default):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default
SET = _arg("--set", "questions2.json"); TAG = _arg("--tag", "chat2")
data = json.load(open(os.path.join(HERE, SET), encoding="utf-8"))
today = date.fromisoformat(data["today"]); qs = data["questions"]
if "--yes" not in sys.argv: sys.exit(f"{len(qs)}문제, 약 {len(qs)*2.6:.0f}원. 실행하려면 --yes")
def one(q):
    for wait in (0, 20, 40, 60):  # 분당 입력 토큰 한도(429)에 걸리면 기다렸다 다시
        time.sleep(wait)
        try:
            r = chat.answer(q["question"], history=q.get("history"), today=today); r["id"] = q["id"]; return r
        except Exception as e:
            if "429" not in str(e) and "rate" not in str(e).lower():
                raise
    raise RuntimeError("429 반복: " + q["id"])
t0 = time.time()
with cf.ThreadPoolExecutor(int(_arg('--workers', '2'))) as ex: res = list(ex.map(one, qs))
out = os.path.join(HERE, "results"); os.makedirs(out, exist_ok=True)
path = os.path.join(out, f"{TAG}_{datetime.now():%Y%m%d_%H%M}.jsonl")
with open(path, "w", encoding="utf-8") as f:
    for r in res: f.write(json.dumps(r, ensure_ascii=False) + "\n")
print("saved", path, f"{time.time()-t0:.0f}s", "원", round(sum((r.get('usage') or {}).get('cost_krw',0) for r in res),1))
