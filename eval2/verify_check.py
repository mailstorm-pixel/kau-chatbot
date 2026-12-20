# -*- coding: utf-8 -*-
"""숫자·날짜 확인(verify.py)이 정상 답을 오탐하는지 저장된 답으로 점검 (무료). 근거 글은 chat._doc_block 으로 실제처럼 다시 만든다.
사용: python3 eval2/verify_check.py 파일1.jsonl 파일2.jsonl ...   [--inject]  (--inject: 답의 숫자 하나를 바꿔 잡아내는지도 본다)"""
import json, os, re, sys, random
from datetime import date
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.dirname(HERE))
import chat, verify
from search import get_searcher
S = get_searcher(); byurl = {d["url"]: d for d in S.docs}
today = date(2026, 12, 17)
tot = flag = inj = caught = 0
random.seed(1)
for f in [a for a in sys.argv[1:] if not a.startswith("--")]:
    for l in open(f, encoding="utf-8"):
        r = json.loads(l)
        if not r.get("sources"): continue
        ev = ""
        for i, s in enumerate((r.get("sources") or []) + (r.get("image_notices") or []), 1):
            d = byurl.get(s["url"])
            if d: ev += "\n" + chat._doc_block(i, S.hit_for(d, today), today, 5000, always_period=True)
        tot += 1
        bad = verify.unsupported(r["answer"], ev, today, r["question"])
        if bad:
            flag += 1; print("FLAG", os.path.basename(f)[:8], r["question"][:28], bad)
        if "--inject" in sys.argv:
            m = list(re.finditer(r"(\d{2,4})(학점|점|명|원)", r["answer"]))
            if m and not bad:
                x = random.choice(m); fake = str(int(x.group(1)) + 37)
                a2 = r["answer"][:x.start()] + fake + r["answer"][x.start() + len(x.group(1)):]
                inj += 1; caught += bool(verify.unsupported(a2, ev, today, r["question"]))
print(f"답 {tot}개 중 표시 붙음 {flag}개 ({flag*100//max(tot,1)}%)")
if "--inject" in sys.argv: print(f"숫자를 일부러 바꾼 답 {inj}개 중 잡아냄 {caught}개")
