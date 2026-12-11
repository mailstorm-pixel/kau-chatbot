# -*- coding: utf-8 -*-
"""공지 검색. 질문과 글자가 많이 겹치는 공지를 찾아 점수순으로 돌려준다.

방법: 한국어는 띄어쓰기·조사 때문에 단어 단위로 맞추기 어려워서, 글자 2개씩 묶은
조각(바이그램)으로 겹침을 센다 (BM25 라는 흔한 검색 점수 계산법). 제목에서 겹치면
본문보다 3배 쳐 주고, 최근 글일수록 점수를 더 준다.

나중에 그림 글자 읽기(OCR) 결과를 notice_ocr 표에 넣으면 자동으로 검색 대상에 들어간다.
나중에 AI 임베딩 검색으로 바꾸더라도 search(question, k) 모양만 지키면 chat.py 는 안 바뀐다.
"""
import json
import math
import os
import re
import sqlite3
from collections import Counter, defaultdict
from datetime import date

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "notices.db")

# 본문이 이보다 짧으면 '글이 거의 없는 공지'(대개 포스터 그림)로 본다
MIN_TEXT = 80
TITLE_WEIGHT = 3
# 첨부파일 글자는 길고 양식(빈칸)이 많아서, 검색·답변에는 앞부분만 쓴다
ATTACH_PER_FILE = 3000
ATTACH_PER_NOTICE = 6000
K1, B = 1.2, 0.75

# 검색에 도움이 안 되는 말 (질문 말투)
STOP = ["알려줘", "알려주세요", "알려 줘", "언제야", "언제까지", "언제", "어떻게", "어디서", "어디",
        "뭐야", "무엇", "있어", "있나요", "있어요", "해야", "하나요", "해요", "인가요", "궁금",
        "관련", "공지", "안내", "좀", "요?", "?", "!", "."]
# '언제까지', '공지' 같은 말은 빼되 '신청', '기간' 처럼 뜻 있는 말은 남긴다


def _clean(text: str) -> str:
    text = (text or "").lower()
    return re.sub(r"[^0-9a-z가-힣]+", " ", text)


def grams(text: str):
    """글자 2개 조각 + 영문/숫자 단어. 띄어쓰기를 넘어 붙지 않게 단어마다 자른다."""
    out = []
    for w in _clean(text).split():
        if len(w) == 1:
            out.append(w)
        else:
            out.extend(w[i:i + 2] for i in range(len(w) - 1))
    return out


def _strip_stop(q: str) -> str:
    for s in STOP:
        q = q.replace(s, " ")
    return q


# 같은 뜻 말 묶음: 질문에 하나가 있으면 나머지도 함께 찾는다 (학생 말 ↔ 공지에 쓰는 말)
SYNONYMS = [
    ["겨울", "동계"], ["여름", "하계"],
    ["기숙사", "생활관"],
    ["학사경고", "성적경고"],
    ["분납", "분할납부", "분할징수"],
    ["모의토익", "모의toeic", "영어학력평가"], ["토익", "toeic"],
    ["졸업식", "학위수여식"],
    ["교환학생", "파견학생", "교환방문"],
    ["기말고사", "기말시험"], ["중간고사", "중간시험"],
    ["강의평가", "수업평가"],
    ["복전", "복수전공"],
    ["도서관", "학술정보관"],
    ["학식", "학생식당"],
    ["근로장학", "근로학생"],
    ["수강정정", "수강변경"],
]


def expand(q: str) -> str:
    """질문에 같은 뜻 말이 있으면 묶음의 다른 말을 뒤에 붙인다."""
    low = (q or "").lower().replace(" ", "")
    add = []
    for group in SYNONYMS:
        if any(w in low for w in group):
            add += [w for w in group if w not in low and w not in add]
    return q + (" " + " ".join(add) if add else "")


def query_grams(q: str):
    return grams(_strip_stop(q))


class Searcher:
    def __init__(self, path: str = DB_PATH):
        db = sqlite3.connect(path)
        db.row_factory = sqlite3.Row
        ocr = {}
        has_ocr = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='notice_ocr'").fetchone()
        if has_ocr:  # 다음 단계(그림 글자 읽기)에서 만들 표: source, board, post_id, text
            for r in db.execute("SELECT source, board, post_id, text FROM notice_ocr"):
                ocr[(r["source"], r["board"], r["post_id"])] = r["text"] or ""
        att = defaultdict(list)
        has_att = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='notice_attach'").fetchone()
        if has_att:  # attach.py 가 뽑은 첨부파일 글자 (hwp, pdf 등)
            for r in db.execute("SELECT source, board, post_id, name, text FROM notice_attach "
                                "WHERE status='ok' ORDER BY rowid"):
                att[(r["source"], r["board"], r["post_id"])].append(
                    f"[첨부: {r['name']}]\n{(r['text'] or '')[:ATTACH_PER_FILE]}")
        self.docs = []
        for r in db.execute("SELECT * FROM notices"):
            d = dict(r)
            key = (d["source"], d["board"], d["post_id"])
            d["ocr"] = ocr.get(key, "")
            d["attach"] = "\n".join(att.get(key, []))[:ATTACH_PER_NOTICE]
            d["images"] = json.loads(d["images"] or "[]")
            d["attachments"] = json.loads(d["attachments"] or "[]")
            self.docs.append(d)
        db.close()
        self._build()

    def _build(self):
        self.index = defaultdict(list)   # 조각 -> [(글 번호, 나온 횟수)]
        self.lens = []
        for i, d in enumerate(self.docs):
            tf = Counter()
            for g in grams(d["title"]):
                tf[g] += TITLE_WEIGHT
            for g in grams(d["body"] + "\n" + d["ocr"] + "\n" + d["attach"]):
                tf[g] += 1
            for img in d["images"]:  # 그림 설명(alt)도 조금은 단서가 된다
                for g in grams(img.get("alt", "")):
                    tf[g] += 1
            for g, c in tf.items():
                self.index[g].append((i, c))
            self.lens.append(sum(tf.values()))
        self.avg = sum(self.lens) / max(1, len(self.lens))
        n = len(self.docs)
        self.idf = {g: math.log(1 + (n - len(p) + 0.5) / (len(p) + 0.5)) for g, p in self.index.items()}

    @staticmethod
    def kind(d) -> str:
        """text: 글로 된 공지 / image: 글이 거의 없고 그림만 있는 공지 / short: 글도 그림도 거의 없음"""
        if len((d["body"] or "").strip()) + len(d["ocr"].strip()) + len(d["attach"].strip()) >= MIN_TEXT:
            return "text"
        return "image" if d["images"] else "short"

    def search(self, question: str, k: int = 8, today: date = None):
        today = today or date.today()
        question = expand(question)
        qg = Counter(query_grams(question))
        if not qg:
            return []
        scores = defaultdict(float)
        for g, qn in qg.items():
            idf = self.idf.get(g)
            if not idf:
                continue
            for i, tf in self.index[g]:
                norm = tf * (K1 + 1) / (tf + K1 * (1 - B + B * self.lens[i] / self.avg))
                scores[i] += idf * norm * min(qn, 2)
        if not scores:
            return []
        # 질문 낱말이 통째로 들어 있으면 더 쳐 준다 (조각만 흩어져 겹치는 긴 글 방지)
        words = [w for w in _clean(_strip_stop(question)).split() if len(w) >= 2]
        top = sorted(scores, key=scores.get, reverse=True)[:400]
        base_best = scores[top[0]]
        for i in top:
            d = self.docs[i]
            title = _clean(d["title"]).replace(" ", "")
            text = _clean(d["body"] + d["ocr"]).replace(" ", "")
            for w in words:
                if w in title:
                    scores[i] += base_best * 0.5
                elif w in text:
                    scores[i] += base_best * 0.2
        best = max(scores.values())
        out = []
        for i, s in scores.items():
            if s < best * 0.35:  # 너무 약하게 겹치는 글은 버린다
                continue
            d = self.docs[i]
            try:
                age = (today - date.fromisoformat(d["posted_at"])).days
            except (TypeError, ValueError):
                age = 3650
            recency = 0.45 + 0.55 * math.exp(-max(age, 0) / 365)  # 1년 지나면 약 0.65배
            out.append((s * recency, i))
        out.sort(reverse=True)
        hits = []
        for s, i in out[:k]:
            d = self.docs[i]
            hits.append({
                "score": round(s, 2), "kind": self.kind(d),
                "board": d["board"], "post_id": d["post_id"], "title": d["title"],
                "posted_at": d["posted_at"], "department": d["department"],
                "body": d["body"], "ocr": d["ocr"], "attach": d["attach"], "url": d["url"],
                "images": d["images"], "attachments": d["attachments"],
            })
        return hits


_searcher = None


def get_searcher() -> Searcher:
    global _searcher
    if _searcher is None:
        _searcher = Searcher()
    return _searcher


if __name__ == "__main__":
    import sys
    import time
    t = time.time()
    s = get_searcher()
    print(f"색인 {len(s.docs)}개, {time.time() - t:.1f}초")
    for h in s.search(" ".join(sys.argv[1:]) or "수강신청 기간"):
        print(h["score"], h["kind"], h["posted_at"], h["board"], h["title"][:50])
