# -*- coding: utf-8 -*-
"""이어 묻기 시험지(questions7.json): 앞 질문(정답 공지를 찾은 것) 뒤에 주제를 생략한 짧은 후속 질문을 Haiku 가 쓴다.
앞 대화에는 '질문 + 공지 제목을 알려 주는 짧은 답'이 들어간다. 정답은 같은 공지. 36문제 + 주제 바꾸기 4문제(새 질문은 앞 대화와 무관해야 함)."""
import json, os, re, sys, time
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE); sys.path.insert(0, ROOT)
import chat, sqlite3
from datetime import date
d = json.load(open(os.path.join(HERE, "questions6.json"), encoding="utf-8")); today = date(2026, 12, 17)
db = sqlite3.connect(os.path.join(ROOT, "data", "notices.db"))
SYS = "학생이 공지에 대해 질문하고 챗봇이 답했습니다. 학생이 이어서 묻는 짧은 후속 질문을 한 줄 쓰세요. 규칙: 공지 이름·주제어를 다시 말하지 않고 '그거·거기·그럼·아까 그·대상은?·언제까지야?' 처럼 말을 생략할 것, 공지 본문에 답이 있는 것, 20자 안팎. 반드시 'Q: ' 로 시작하는 한 줄만 출력."
Q = []
for q in d["questions"]:
    if len(Q) >= 36: break
    pid = q["post_ids"][0]
    rw, kind, intent, listing, bd, n_text, hits = chat.retrieve(q["question"], today)
    if kind == "offtopic" or pid not in [h["post_id"] for h in hits[:n_text]]: continue  # 앞 질문이 이미 맞게 찾아지는 것만
    body = db.execute("select body from notices where post_id=?", (pid,)).fetchone()[0][:1200]
    f = ""
    for _ in range(3):
        r = chat._client().messages.create(model="claude-haiku-5-5", max_tokens=120, system=SYS,
            messages=[{"role": "user", "content": f"[학생 질문] {q['question']}\n[공지 제목] {q['expect']}\n[본문] {body}"}])
        m = re.search(r"Q:\s*(.+)", "".join(x.text for x in r.content if x.type == "text"))
        if m and 4 <= len(m.group(1).strip()) <= 50: f = m.group(1).strip().strip('"'); break
    if not f: continue
    hist = [{"role": "user", "content": q["question"]}, {"role": "assistant", "content": f"'{q['expect']}' 공지 기준으로 안내드려요. [1]"}]
    Q.append({"id": f"F{len(Q)+1:02d}", "type": "F", "question": f, "history": hist, "expect": q["expect"], "post_ids": [pid], "need": 1, "mode": "answer", "forbid": ""})
# 주제 바꾸기: 앞 대화와 상관없이 새 질문이 스스로 맞는 공지를 찾아야 한다
sw = [("동계 계절학기 수강신청은 언제야?", None), ("복수전공 신청 학점은 몇 학점이야?", None), ("입영휴학 신청은 어떻게 해?", None), ("재입학 신청 자격이 뭐야?", None)]
for i, (qq, _) in enumerate(sw):
    base = Q[i * 7]
    Q.append({"id": f"F{len(Q)+1:02d}", "type": "FS", "question": qq, "history": base["history"], "expect": "주제 바꾸기", "post_ids": [], "need": 1, "mode": "switch", "forbid": ""})
json.dump({"today": "2026-12-17", "note": "이어 묻기 시험(AI가 만든 후속 질문)", "questions": Q}, open(os.path.join(HERE, "questions7.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print(len(Q))
for x in Q[:40]: print(x["id"], x["question"])
