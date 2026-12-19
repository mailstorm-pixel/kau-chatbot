# -*- coding: utf-8 -*-
"""대규모 검색 시험지(questions6.json) 만들기: 실제 공지 120개를 골라, AI(Haiku)가 '이 공지가 답인 학생 말투 질문'을 한 줄 쓴다.
제목 낱말을 그대로 쓰지 않고 유사어·구어·줄임말로 쓰게 한다(처음 보는 질문). 한 번만 만들고 파일로 고정. 비용 약 15원, 순차 실행."""
import json, os, random, re, sqlite3, sys, time
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE); sys.path.insert(0, ROOT)
import chat
c = sqlite3.connect(os.path.join(ROOT, "data", "notices.db"))
rows = c.execute("select post_id,board,title,body from notices where posted_at>='2025-10-01' and length(body)>250 and board in ('학사공지','일반공지') order by post_id").fetchall()
random.seed(20261219); random.shuffle(rows)
seen, pick = set(), []
for pid, b, t, body in rows:
    key = re.sub(r"[^가-힣A-Za-z]", "", t)[:7]
    if key in seen or re.search(r"합격|결과|당첨|폐강|휴강|안내문 변경", t): continue
    seen.add(key); pick.append((pid, b, t, body))
    if len(pick) == 120: break
SYS = "당신은 한국항공대 재학생입니다. 아래 공지 하나가 정답이 되는 질문을 학생 말투로 한 줄만 쓰세요. 규칙: 공지 제목의 낱말을 그대로 쓰지 말고 같은 뜻의 다른 말·줄임말·구어체로 바꿔 쓰기(예: 기숙사→생활관 말고 '사감 있는 곳'처럼 자연스럽게), 공지 번호·날짜를 직접 말하지 않기, 공지 본문에 답이 있는 구체적 질문, 반드시 'Q: ' 로 시작하는 한 줄로만 출력."
Q = []
for i, (pid, b, t, body) in enumerate(pick, 1):
    q = ""
    for _ in range(3):
        r = chat._client().messages.create(model="claude-haiku-5-5", max_tokens=200, system=SYS,
            messages=[{"role": "user", "content": f"[제목] {t}\n[본문] {body[:1200]}"}])
        txt = "".join(x.text for x in r.content if x.type == "text")
        m = re.search(r"Q:\s*(.+)", txt)
        cand = m.group(1).strip().strip('"') if m else ""
        if len(cand) >= 10 and "말투" not in cand and "한 줄" not in cand:
            q = cand; break
    if not q: continue
    Q.append({"id": f"L{len(Q)+1:03d}", "type": "L", "question": q, "expect": t, "post_ids": [pid], "need": 1, "mode": "answer", "forbid": ""})
    time.sleep(0.5)
json.dump({"today": "2026-12-17", "note": "대규모 검색 시험(공지→학생 질문, AI가 만든 처음 보는 질문)", "questions": Q}, open(os.path.join(HERE, "questions6.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print(len(Q))
