# -*- coding: utf-8 -*-
"""시간 표현 시험(무료, API 안 씀). 질문마다 (1) 마감 범위를 맞게 읽었는지 (2) 돌려준 공지의 마감일이 그 범위인지 본다.
사용: .venv/bin/python eval2/run_time.py [--detail]"""
import json, os, sys
from datetime import date
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.dirname(HERE))
import dates
from search import get_searcher
data = json.load(open(os.path.join(HERE, "questions_time.json"), encoding="utf-8"))
today = date.fromisoformat(data["today"]); S = get_searcher()
ok_win = ok_ret = n_win = 0; bad = []
for q in data["questions"]:
    got = dates.deadline_window(q["q"], today)
    got_s = [d.isoformat() for d in got] if got else None
    win_ok = got_s == q["exp"]; n_win += 1; ok_win += win_ok
    hits = S.search(q["q"], k=30, today=today)
    line = f'{q["id"]} {"OK " if win_ok else "NG "}{q["q"]}  → {got_s}'
    if q["exp"]:
        lo, hi = map(date.fromisoformat, q["exp"])
        inside = [h for h in S.docs if S._ends_between(h, lo, hi)] if hi >= today else []  # 지난 날짜는 '신청 가능' 목록에 안 나옴
        ret_ok = all(h['period'].get('end') and lo <= h['period']['end'] <= hi and not h['period'].get('title_closed') for h in hits)
        # 범위 안에 공지가 있는데 하나도 못 돌려주면 실패, 범위 밖 공지를 섞어 주면 실패
        ret_ok = ret_ok and (bool(hits) or not inside)
        ok_ret += ret_ok
        line += f"   정답공지 {len(inside)}개 / 돌려줌 {len(hits)}개 {'OK' if ret_ok else 'NG'}"
    if not win_ok: bad.append(q["id"])
    if "--detail" in sys.argv or not win_ok: print(line)
print(f"\n범위 해석 {ok_win}/{n_win}, 검색 결과 맞음 {ok_ret}/{sum(1 for q in data['questions'] if q['exp'])}  실패: {bad}")
