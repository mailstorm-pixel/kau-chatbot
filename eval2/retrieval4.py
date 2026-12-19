# -*- coding: utf-8 -*-
"""무료 검색 점검: 정답 글이 AI에게 '보이는 목록'(chat.answer 와 같은 방식)에 들어오는가.
사용: python eval2/retrieval4.py [--set questions4.json] [--show]   (AI 호출 없음, 비용 0원)"""
import json, os, sys
from collections import defaultdict
from datetime import date
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import chat
from dates import open_intent
from search import get_searcher
SET = sys.argv[sys.argv.index("--set") + 1] if "--set" in sys.argv else "questions4.json"
d = json.load(open(os.path.join(HERE, SET), encoding="utf-8")); today = date.fromisoformat(d["today"])
S = get_searcher(); rows = []
for q in d["questions"]:
    query = chat._search_query(q["question"], q.get("history")) if q.get("history") else q["question"]
    rw, kind, intent, listing, by_deadline, n_text, hits = chat.retrieve(query, today)
    text_hits = [h for h in hits if h["kind"] == "text"][:n_text]
    cut = hits.index(text_hits[-1]) if text_hits else len(hits)
    img = [h for h in hits[:max(cut + 1, 3)] if h["kind"] != "text"][:chat.MAX_IMAGE_CARDS]
    shown = [h["post_id"] for h in hits if h in text_hits or h in img]
    rel = S.relevance(query) if text_hits and not listing else None
    low = rel is not None and rel < chat.RELEVANCE_MIN
    want = q["post_ids"]; got = [p for p in want if p in shown]
    rank = [shown.index(p) + 1 for p in got]
    ok = (len(got) >= q.get("need", 1)) if want else None
    if q["mode"] == "decline": ok = (kind == "offtopic") or (not shown) or low  # 무관 질문은 '관련 없음'으로 걸러져야 함
    rows.append((q, shown, got, rank, ok, rel, low, kind, rw))
by = defaultdict(lambda: [0, 0])
for q, shown, got, rank, ok, rel, low, kind, rw in rows:
    if ok is None: continue
    by[q["type"]][1] += 1; by[q["type"]][0] += bool(ok)
    if "--show" in sys.argv or not ok:
        print(("OK " if ok else "XX ") + q["id"], q["question"][:34], "| 정답", got, rank, "|", kind, rw.get("terms","")[:40], "| 보임", shown[:8], "" if rel is None else f"| rel {rel:.2f}{' (거절)' if low else ''}")
print("\n유형별 (정답 글이 AI에게 보인 문제 / 전체):")
for t, (a, b) in by.items(): print(f"  {t:3s} {a}/{b}")
print("합계", sum(a for a, b in by.values()), "/", sum(b for a, b in by.values()))
