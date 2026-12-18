# -*- coding: utf-8 -*-
"""조건형 시험 자동 채점(must/bad 문구) + 답 보기. 사용: python3 eval2/show5.py <결과파일> [--full]"""
import json, sys, os
H = os.path.dirname(os.path.abspath(__file__))
qs = {q["id"]: q for q in json.load(open(os.path.join(H, "questions5.json"), encoding="utf-8"))["questions"]}
rs = [json.loads(l) for l in open(sys.argv[1], encoding="utf-8")]
ok = 0
for r in rs:
    q = qs[r["id"]]; a = r["answer"]
    miss = [m for m in q["must"] if not any(x in a for x in m)]
    bad = [b for b in q["bad"] if b in a]
    good = not miss and not bad; ok += good
    print(("OK " if good else "XX "), r["id"], q["question"][:40], "| 빠진:", [m[0] for m in miss], "| 틀린말:", bad)
    if "--full" in sys.argv: print(a, "\n")
print(f"{ok}/{len(rs)}")
