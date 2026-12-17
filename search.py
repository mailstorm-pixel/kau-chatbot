# -*- coding: utf-8 -*-
"""공지 검색. 질문과 글자가 많이 겹치는 공지를 찾아 점수순으로 돌려준다.

방법: 한국어는 띄어쓰기·조사 때문에 단어 단위로 맞추기 어려워서, 글자 2개씩 묶은
조각(바이그램)으로 겹침을 센다 (BM25 라는 흔한 검색 점수 계산법). 제목에서 겹치면
본문보다 3배 쳐 주고, 최근 글일수록 점수를 더 준다.

나중에 그림 글자 읽기(OCR) 결과를 notice_ocr 표에 넣으면 자동으로 검색 대상에 들어간다.
나중에 AI 임베딩 검색으로 바꾸더라도 search(question, k) 모양만 지키면 chat.py 는 안 바뀐다.
"""
import math
import re
import threading
import time
from collections import Counter, defaultdict
from datetime import date, timedelta

import storage
from dates import OPEN_STOP, apply_period, open_intent, status

# 본문이 이보다 짧으면 '글이 거의 없는 공지'(대개 포스터 그림)로 본다
MIN_TEXT = 80
TITLE_WEIGHT = 3
K1, B = 1.2, 0.75
# '지금 신청 가능한 것' 질문에서 신청 상태에 따라 점수에 곱하는 값
STATUS_FACTOR = {"open": 1.0, "upcoming": 0.8, "unknown": 0.6, "closed": 0.45}
BOARDS = ["학사공지", "일반공지"]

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
    def __init__(self, docs=None):
        # DB 에서 읽는 일은 storage.py 가 한다 (SQLite 파일이든 나중의 다른 DB 든 상관없게)
        self.docs = docs if docs is not None else storage.load_documents()
        for d in self.docs:  # 신청 기간 자동 추정 (본문 + 그림 글자에서. 첨부 양식은 빼고)
            d["period"] = apply_period(d["title"], d["body"] + "\n" + d.get("ocr", ""), d["posted_at"])
        self._pos = {id(d): i for i, d in enumerate(self.docs)}
        self._calendar = None
        self._build()

    def calendar(self):
        """학기별 학사일정 근거 날짜 (academic.py). 처음 쓸 때 한 번만 만든다."""
        if self._calendar is None:
            from academic import build
            self._calendar = build(self.docs)
        return self._calendar

    def hit_for(self, doc, today):
        """공지 dict 를 검색 결과 모양으로 바꾼다 (학사일정 근거 공지를 답 목록에 넣을 때)."""
        return self._hit(self._pos[id(doc)], 0.0, today)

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

    def _bm25(self, qg: Counter, allowed=None):
        scores = defaultdict(float)
        for g, qn in qg.items():
            idf = self.idf.get(g)
            if not idf:
                continue
            for i, tf in self.index[g]:
                if allowed is not None and i not in allowed:
                    continue
                norm = tf * (K1 + 1) / (tf + K1 * (1 - B + B * self.lens[i] / self.avg))
                scores[i] += idf * norm * min(qn, 2)
        return scores

    def _hit(self, i, score, today):
        d = self.docs[i]
        return {
            "score": round(score, 2), "kind": self.kind(d),
            "board": d["board"], "post_id": d["post_id"], "title": d["title"],
            "posted_at": d["posted_at"], "department": d["department"],
            "body": d["body"], "ocr": d["ocr"], "attach": d["attach"], "url": d["url"],
            "images": d["images"], "attachments": d["attachments"],
            "period": d["period"], "status": status(d["period"], today),
        }

    @staticmethod
    def _recency(d, today):
        try:
            age = (today - date.fromisoformat(d["posted_at"])).days
        except (TypeError, ValueError):
            age = 3650
        return 0.45 + 0.55 * math.exp(-max(age, 0) / 365)  # 1년 지나면 약 0.65배

    def search(self, question: str, k: int = 8, today: date = None):
        """질문과 맞는 공지를 점수순으로 돌려준다.
        - '학사공지에서 …'처럼 게시판을 말하면 그 게시판에서만 찾는다.
        - '지금 신청 가능한 …', '일주일 안에 마감되는 …' 같은 질문이면 신청 기간(자동 추정)을 보고
          진행 중인 공지를 앞으로 올린다. 주제 말이 없으면(예: '지금 신청 받는 거 뭐 있어?')
          진행 중인 공지를 마감이 빠른 순으로 돌려준다."""
        today = today or date.today()
        board = next((b for b in BOARDS if b in (question or "")), None)
        allowed = None
        if board:
            question = question.replace(board, " ")
            allowed = {i for i, d in enumerate(self.docs) if d["board"] == board}
        intent = open_intent(question)
        if intent:
            topic = question
            for w in sorted(OPEN_STOP, key=len, reverse=True):
                topic = topic.replace(w, " ")
            if not [w for w in _clean(_strip_stop(topic)).split() if len(w) >= 2]:
                return self._open_list(today, k, allowed, intent["window"])
            question = topic
        return self._search(question, k, today, allowed, intent)

    def _open_list(self, today, k, allowed, window):
        """주제 없이 '지금 신청 받는 것'을 물을 때: 진행 중 → 곧 시작 순, 마감이 빠른 것부터."""
        rows = []
        for i, d in enumerate(self.docs):
            if allowed is not None and i not in allowed:
                continue
            st = status(d["period"], today)
            end, start = d["period"]["end"], d["period"]["start"]
            if st == "open" or (st == "upcoming" and start and (start - today).days <= 7):
                if window and (end - today).days > window:
                    continue
                rows.append(((st != "open", end), i))
        rows.sort()
        return [self._hit(i, 1.0, today) for _, i in rows[:k]]

    def _search(self, question, k, today, allowed, intent):
        question = expand(question)
        qg = Counter(query_grams(question))
        if not qg:
            return []
        scores = self._bm25(qg, allowed)
        if not scores:
            return []
        # 질문 낱말이 통째로 들어 있으면 더 쳐 준다 (조각만 흩어져 겹치는 긴 글 방지)
        words = [w for w in _clean(_strip_stop(question)).split() if len(w) >= 2]
        top = sorted(scores, key=scores.get, reverse=True)[:400]
        base_best = scores[top[0]]
        in_title = set()
        for i in top:
            d = self.docs[i]
            title = _clean(d["title"]).replace(" ", "")
            text = _clean(d["body"] + d["ocr"]).replace(" ", "")
            for w in words:
                if w in title:
                    scores[i] += base_best * 0.5
                    in_title.add(i)
                elif w in text:
                    scores[i] += base_best * 0.2
        best = max(scores.values())
        out = []
        for i, s in scores.items():
            if s < best * 0.35:  # 너무 약하게 겹치는 글은 버린다
                continue
            d = self.docs[i]
            s *= self._recency(d, today)
            if intent:
                st = status(d["period"], today)
                s *= STATUS_FACTOR[st]
                if st == "unknown" and self._recency(d, today) < 0.95:  # 기간을 모르는 한 달 넘은 글
                    s *= 0.6
            out.append((s, i))
        out.sort(reverse=True)
        # 주제 맞추기: 제목에 질문 낱말이 든 공지가 위에 있으면, 제목이 질문과 전혀 안 겹치면서
        # 점수도 한참 낮은 공지(본문·첨부에 낱말이 스쳐 지나간 글)는 뺀다.
        # 예) '조기졸업' 질문에 다른 대학 학점교류 안내의 첨부(가이드북)가 섞이는 것 막기
        titled = [s for s, i in out[:k] if i in in_title]
        if titled:
            cut = titled[0] * 0.85
            out = [(s, i) for s, i in out if i in in_title or s >= cut]
        return [self._hit(i, s, today) for s, i in out[:k]]


_searcher = None
_checked = 0.0
_version = None
_lock = threading.Lock()
RELOAD_CHECK_SECONDS = 60  # 1분에 한 번 DB 가 바뀌었는지 보고, 바뀌었으면 색인을 다시 만든다


def get_searcher() -> Searcher:
    """검색기를 하나만 만들어 같이 쓴다. 수집기가 새 글을 넣으면(자동 갱신) 서버를 다시 켜지 않아도
    1분 안에 새 색인으로 바뀐다."""
    global _searcher, _checked, _version
    now = time.time()
    if _searcher is not None and now - _checked < RELOAD_CHECK_SECONDS:
        return _searcher
    with _lock:
        if _searcher is not None and now - _checked < RELOAD_CHECK_SECONDS:
            return _searcher
        _checked = now
        try:
            v = storage.data_version()
        except Exception:
            v = _version
        if _searcher is None or v != _version:
            _searcher, _version = Searcher(), v
    return _searcher


if __name__ == "__main__":
    import sys
    import time
    t = time.time()
    s = get_searcher()
    print(f"색인 {len(s.docs)}개, {time.time() - t:.1f}초")
    for h in s.search(" ".join(sys.argv[1:]) or "수강신청 기간"):
        print(h["score"], h["kind"], h["status"], h["posted_at"], h["board"], h["title"][:50])
