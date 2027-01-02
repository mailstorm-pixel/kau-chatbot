# -*- coding: utf-8 -*-
"""공지 검색. 질문과 글자가 많이 겹치는 공지를 찾아 점수순으로 돌려준다.

방법: 한국어는 띄어쓰기·조사 때문에 단어 단위로 맞추기 어려워서, 글자 2개씩 묶은
조각(바이그램)으로 겹침을 센다 (BM25 라는 흔한 검색 점수 계산법). 제목에서 겹치면
본문보다 3배 쳐 주고, 최근 글일수록 점수를 더 준다.

나중에 그림 글자 읽기(OCR) 결과를 notice_ocr 표에 넣으면 자동으로 검색 대상에 들어간다.
나중에 AI 임베딩 검색으로 바꾸더라도 search(question, k) 모양만 지키면 chat.py 는 안 바뀐다.
"""
import math
import os
import re
import threading
import time
from collections import Counter, defaultdict
from datetime import date, timedelta

import storage
from dates import OPEN_STOP, TIME_WORDS, apply_period, open_intent, status

# 본문이 이보다 짧으면 '글이 거의 없는 공지'(대개 포스터 그림)로 본다
MIN_TEXT = 80
TITLE_WEIGHT = 3
K1, B = 1.2, 0.75
# '지금 신청 가능한 것' 질문에서 신청 상태에 따라 점수에 곱하는 값
STATUS_FACTOR = {"open": 1.0, "upcoming": 0.8, "unknown": 0.6, "closed": 0.45}
BOARDS = ["학사공지", "일반공지"]
# '마감되는 프로그램 알려줘'의 '프로그램'처럼 주제가 아닌 말: 이 말만 남으면 주제 없는 질문으로 본다
GENERIC_TOPIC = {"신청", "지원", "공지", "프로그램", "행사", "활동", "프로그램들", "모집", "공고", "대회", "신청서", "일정"}

# '가장 최근 공지' 질문에서 주제가 아닌 말
RECENT_STOP = ["이번 달", "이번달", "이번 주", "이번주", "보여줘", "보여 줘", "만 ", "가장 최근에", "가장 최근", "제일 최근", "최근에", "최근", "최신", "방금", "새로", "올라온", "올라왔", "올린",
               "뭐야", "뭐지", "알려줘", "보여줘", "가장", "제일", "무슨", "있어", "있나요"]

# 검색에 도움이 안 되는 말 (질문 말투)
STOP = ["알려줘", "알려주세요", "알려 줘", "언제야", "언제까지", "언제", "어떻게", "어디서", "어디",
        "뭐야", "무엇", "있어", "있나요", "있어요", "해야", "하나요", "해요", "인가요", "궁금",
        "관련", "공지", "안내", "좀", "요?", "?", "!", "."]
# '언제까지', '공지' 같은 말은 빼되 '신청', '기간' 처럼 뜻 있는 말은 남긴다


def _clean(text: str) -> str:
    text = (text or "").lower()
    text = re.sub(r"[^0-9a-z가-힣]+", " ", text)
    # 'ai빌더스'처럼 영어와 한글이 붙어 있으면 떼어 준다 (영문 제목 'AI Builders'와 맞추기 위해)
    return re.sub(r"(?<=[a-z])(?=[가-힣])|(?<=[가-힣])(?=[a-z])", " ", text)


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
    ["강의평가", "수업평가", "교수평가", "교수님평가"],
    ["복전", "복수전공", "이중전공", "더블전공"],
    ["푸드트럭", "밥차"],
    ["도서관", "학술정보관"],
    ["학식", "학생식당"],
    ["근로장학", "근로학생", "알바", "아르바이트"],
    ["수강정정", "수강변경", "수강신청변경"],
    # 영어로 적힌 공지 제목 ↔ 학생이 한글로 쓰는 말 (로마자 발음 비교로 못 잡는 것까지 같이 묶는다)
    ["빌더스", "빌더", "builders", "builder"], ["챌린지", "challenge"], ["에이아이", "ai"],
    ["카우", "kau"], ["챗봇", "chatbot"], ["해커톤", "hackathon"], ["아이디어톤", "ideathon"], ["메이커톤", "makeathon"],
    ["멘토링", "mentoring"], ["인턴", "인턴십", "intern", "internship"],
    ["마이크로디그리", "microdegree"], ["드림클래스", "dreamclass"],
    ["오리엔테이션", "ot", "오티"], ["역량관리시스템", "scm", "학생역량관리시스템"],
    ["종합정보시스템", "종정시", "his"], ["총학생회", "총학"], ["오픽", "opic"], ["토플", "toefl"], ["텝스", "teps"],
    ["프로그래밍", "programming"], ["코딩", "coding"],
]


# 다른 대학에 가서 듣는 '학점교류' 안내: 학교마다 한 건씩 올라와 수가 많다. 질문이 학점교류나 다른 대학을 말하지 않았으면
# 우리 학교 일정을 밀어내지 않게 점수를 깎는다 (예: '수강정정 기간'에 다른 대학 정정 기간만 나오던 문제)
_EXCHANGE_TITLE = re.compile(r"학점\s*교류")
_EXCHANGE_Q = re.compile(r"교류|타\s*대|다른\s*(?:대학|학교)|(?<!항공)(?<!항)대학교에서|[가-힣]{2}대(?:학교)?(?=$|[\s에의로랑]|학점|계절)")
_OWN_SCHOOL = re.compile(r"(?:한국)?항공대(?:학교)?|한항대|항대|우리\s*(?:대학|학교)")
EXCHANGE_FACTOR = 0.35


def asks_exchange(q: str) -> bool:
    return bool(_EXCHANGE_Q.search(_OWN_SCHOOL.sub(" ", q or "")))


def expand(q: str) -> str:
    """질문에 같은 뜻 말이 있으면 묶음의 다른 말을 뒤에 붙인다. (영문 말은 낱말 단위로만 비교)"""
    low = _clean(q).replace(" ", "")
    toks = set(_clean(q).split())
    add = []
    for group in SYNONYMS:
        hit = any((w in toks) if w.isascii() else (w in low) for w in group)
        if hit:
            add += [w for w in group if w not in low and w not in toks and w not in add]
    return q + (" " + " ".join(add) if add else "")


# ---- 한글로 적은 외래어 ↔ 영어 제목 (예: 빌더스 ↔ builders, 챌린지 ↔ challenge) ----
# 한글을 대충 영어 자음 뼈대로 바꾸고(모음 뺌), 영어 낱말도 같은 식으로 뼈대를 만들어 비교한다.
_INIT_MAP = dict(zip("ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ", ["k", "k", "n", "t", "t", "l", "m", "p", "p", "s", "s", "", "k", "k", "k", "k", "t", "p", ""]))
_CHO = "ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ"
_JONG = [""] + list("ㄱㄲㄳㄴㄵㄶㄷㄹㄺㄻㄼㄽㄾㄿㅀㅁㅂㅄㅅㅆㅇㅈㅊㅋㅌㅍㅎ")
_JONG_MAP = {"ㄱ": "k", "ㄲ": "k", "ㄳ": "k", "ㄴ": "n", "ㄵ": "n", "ㄶ": "n", "ㄷ": "t", "ㄹ": "l", "ㄺ": "l", "ㄻ": "m",
             "ㄼ": "l", "ㄽ": "l", "ㄾ": "l", "ㄿ": "p", "ㅀ": "l", "ㅁ": "m", "ㅂ": "p", "ㅄ": "p", "ㅅ": "t", "ㅆ": "t",
             "ㅇ": "n", "ㅈ": "t", "ㅊ": "t", "ㅋ": "k", "ㅌ": "t", "ㅍ": "p", "ㅎ": ""}


def hangul_skeleton(word: str) -> str:
    out = []
    for ch in word:
        o = ord(ch) - 0xAC00
        if 0 <= o < 11172:
            out.append(_INIT_MAP.get(_CHO[o // 588], ""))
            out.append(_JONG_MAP.get(_JONG[o % 28], ""))
        elif ch.isascii() and ch.isalnum():
            out.append(latin_skeleton(ch))
    return "".join(out)


# 영문 약어(ICT·UNLV …)를 한글로 읽은 말(아이씨티·유엔엘브이) ↔ 영문 약어. 공지 제목의 약어에서 자동으로 만든다.
_LETTER_KO = dict(zip("ABCDEFGHIJKLMNOPQRSTUVWXYZ", ["에이", "비", "씨", "디", "이", "에프", "지", "에이치", "아이", "제이", "케이", "엘", "엠",
                                                       "엔", "오", "피", "큐", "알", "에스", "티", "유", "브이", "더블유", "엑스", "와이", "제트"]))


def acronym_reading(ac: str) -> str:
    return "".join(_LETTER_KO[c] for c in ac if c in _LETTER_KO)


def latin_skeleton(word: str) -> str:
    w = word.lower()
    for a, b in (("ph", "p"), ("ch", "k"), ("sh", "s"), ("th", "t"), ("ck", "k"), ("qu", "k")):
        w = w.replace(a, b)
    w = w.translate(str.maketrans("cgjqxzdbvfr", "kkkkkstpppl"))
    return re.sub(r"[aeiouyhw]", "", w)


def _edit1(a: str, b: str) -> bool:
    """두 글자열이 글자 하나 끼우기·빼기·바꾸기로 같아지는가 (길이 4 이상일 때만 의미 있음)"""
    if a == b:
        return True
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) > len(b):
        a, b = b, a
    i = 0
    while i < len(a) and a[i] == b[i]:
        i += 1
    if len(a) == len(b):
        return a[i + 1:] == b[i + 1:]
    return a[i:] == b[i + 1:]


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
        # 영어 제목 낱말 사전 (한글 외래어 질문을 영어 제목과 이어 주는 데 씀)
        freq = Counter(w for d in self.docs for w in set(re.findall(r"[a-z]{4,}", (d["title"] or "").lower())))
        # 'Build-up'·'Learning Crew'처럼 영어 낱말 둘이 이어진 제목: 한글로는 '빌드업'·'러닝크루'처럼 붙여 쓰므로 둘을 이은 말도 사전에 넣는다
        pairs = Counter()
        for d in self.docs:
            seen = set()
            for a, b in re.findall(r"(?<![a-z])([a-z]{2,})[ \-](?=([a-z]{2,})(?![a-z]))", (d["title"] or "").lower()):
                if len(a + b) >= 5 and (a, b) not in seen:
                    seen.add((a, b))
                    pairs[(a, b)] += 1
        self.latin = defaultdict(list)
        for w, c in freq.items():
            self.latin[latin_skeleton(w)].append((c, w))
        for (a, b), c in pairs.items():
            self.latin[latin_skeleton(a + b)].append((c, f"{a} {b}"))
        self.title_text = " ".join(_clean(d["title"]) for d in self.docs)
        self.acronyms = {}  # 한글로 읽은 약어 -> 영문 약어 (공지 제목에 실제로 쓰인 약어만)
        for ac in {a for d in self.docs for a in re.findall(r"(?<![A-Za-z])[A-Z]{2,6}(?![A-Za-z])", d["title"] or "")}:
            self.acronyms.setdefault(acronym_reading(ac), []).append(ac.lower())
        self.avg = sum(self.lens) / max(1, len(self.lens))
        n = len(self.docs)
        self.idf = {g: math.log(1 + (n - len(p) + 0.5) / (len(p) + 0.5)) for g, p in self.index.items()}

    def phonetic(self, q: str) -> str:
        """질문의 한글 외래어(빌더스 …)와 발음이 비슷한 영어 제목 낱말을 찾아 붙일 말로 돌려준다.
        이미 한글 제목에 나오는 낱말(신청·챌린지 …)은 건드리지 않고, 뼈대가 똑같은 낱말을 먼저 쓴다."""
        add = []
        for w in _clean(q).split():
            if len(w) < 3 or not re.search(r"[가-힣]", w):
                continue
            if not os.environ.get("KAU_NO_EXPAND"):
                for rd, acs in self.acronyms.items():  # '아이씨티'·'유엔엘브이' 처럼 영문 약어를 한글로 읽어 쓴 말
                    if len(rd) >= 4 and (w == rd or w.startswith(rd)):
                        add += [a for a in acs if a not in add]
            in_title = w in self.title_text  # 한글 제목에도 쓰는 말('빌드업 프로젝트')이어도, 영어 제목('Build-up')과 발음이 똑같으면 같이 찾는다
            sk = hangul_skeleton(w)
            if len(sk) < 4:
                continue
            exact = [x for _, x in sorted(self.latin.get(sk, []), reverse=True)]
            if in_title:  # 이미 한글 제목에 있는 말은 영어 낱말 둘을 이은 제목('Build-up' 등)과 맞을 때만 덧붙인다 ('프로그램→program' 같은 흔한 말은 제외)
                exact = [x for x in exact if " " in x]
            if exact:
                found = exact[:2]
            elif in_title:
                continue
            elif len(sk) >= 6:
                near = [(c, x) for k, lst in self.latin.items() if abs(len(k) - len(sk)) <= 1 and _edit1(sk, k) for c, x in lst]
                found = [x for _, x in sorted(near, reverse=True)[:1]]
            else:
                found = []
            add += [x for x in found if x not in add]
        return " ".join(add)

    def relevance(self, question: str) -> float:
        """질문과 가장 잘 맞는 공지가 '질문 조각을 얼마나 많이 채웠는지'(0~1 근처).
        BM25 최고점을 '질문 조각이 전부 알맞게 맞았을 때의 최대 점수'로 나눈 값. 잡담·무관한 질문은 낮게 나온다."""
        qg = Counter(query_grams(expand(question)))
        scores = self._bm25(qg)
        if not scores:
            return 0.0
        pot = sum(self.idf.get(g, 0) * min(n, 2) * (K1 + 1) for g, n in qg.items())
        return max(scores.values()) / pot if pot else 0.0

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

    def latest(self, question: str, k: int = 8, today: date = None, board=None, since=""):
        """'가장 최근에 올라온 …' 질문: 올린 날짜가 가장 새로운 순서로 돌려준다. 질문에 주제 말이 있으면
        그 주제와 맞는 글 중에서, 없으면 (게시판 안의) 전체에서 고른다."""
        today = today or date.today()
        allowed = None
        topic = question
        for b in BOARDS:
            if b in topic:
                board = board or b
                topic = topic.replace(b, " ")
        for w in sorted(RECENT_STOP, key=len, reverse=True):
            topic = topic.replace(w, " ")
        words = [w for w in _clean(_strip_stop(topic)).split() if len(w) >= 2 and w not in GENERIC_TOPIC]
        pool = [i for i, d in enumerate(self.docs) if (not board or d["board"] == board)
                and (d["posted_at"] or "") <= today.isoformat()]
        if since:  # '이번 주/이번 달에 올라온'
            lo = (today - timedelta(days=7)) if since == "week" else today.replace(day=1)
            pool = [i for i in pool if (self.docs[i]["posted_at"] or "") >= lo.isoformat()]
        if words:
            qg = Counter(query_grams(expand(topic)))
            sc = self._bm25(qg, set(pool))
            if sc:
                best = max(sc.values())
                pool = [i for i in pool if sc.get(i, 0) >= best * 0.45]
        pool.sort(key=lambda i: (self.docs[i]["posted_at"] or "", self.docs[i]["post_id"]), reverse=True)
        return [self._hit(i, 1.0, today) for i in pool[:k]]

    def search(self, question: str, k: int = 8, today: date = None, force_open: bool = False, use_dates: bool = True):
        """질문과 맞는 공지를 점수순으로 돌려준다.
        - '학사공지에서 …'처럼 게시판을 말하면 그 게시판에서만 찾는다.
        - '지금 신청 가능한 …', '일주일 안에 마감되는 …' 같은 질문이면 신청 기간(자동 추정)을 보고
          진행 중인 공지를 앞으로 올린다. 주제 말이 없으면(예: '지금 신청 받는 거 뭐 있어?')
          진행 중인 공지를 마감이 빠른 순으로 돌려준다.
        - use_dates=False 면 질문 속 날짜로 공지를 거르지 않는다('1월 15일까지 내면 되지?'처럼 날짜가 맞는지 확인하는 질문)."""
        today = today or date.today()
        board = next((b for b in BOARDS if b in (question or "")), None)
        allowed = None
        if board:
            question = question.replace(board, " ")
            allowed = {i for i, d in enumerate(self.docs) if d["board"] == board}
        intent = open_intent(question, today) if use_dates else None
        if force_open and not intent:  # 너무 넓은 질문('장학금'): 지금 신청 가능한 것을 먼저 보여 주려고 '지금 신청 가능' 질문처럼 다룬다
            intent = {"window": None, "lo": None, "hi": None}
        if intent:
            topic = TIME_WORDS.sub(" ", question) if intent["lo"] else question
            for w in sorted(OPEN_STOP, key=len, reverse=True):
                topic = topic.replace(w, " ")
            if intent["lo"]:  # '오늘 마감'·'이번 주 안에' → 마감일이 그 범위인 공지만 대상으로 삼는다
                allowed = {i for i in (allowed if allowed is not None else range(len(self.docs)))
                           if self._ends_between(self.docs[i], intent["lo"], intent["hi"])}
                if not allowed:
                    return []
            if not [w for w in _clean(_strip_stop(topic)).split() if len(w) >= 2 and w not in GENERIC_TOPIC]:
                return self._open_list(today, k, allowed, intent["window"], intent["lo"] is not None)
            question = topic
        return self._search(question, k, today, allowed, intent)

    def open_in_category(self, word, today, k=3):
        """갈래 말('장학'·'공모전' …)이 제목에 있거나 본문·그림 글자에 여러 번 나오고 지금 신청을 받는 공지. 제목에 있는 것 먼저, 마감 빠른 순."""
        rows = []
        for i, d in enumerate(self.docs):
            if status(d["period"], today) != "open" or d["period"].get("approx"):
                continue
            in_title = word in (d["title"] or "")
            if in_title or ((d["body"] or "") + (d["ocr"] or "")).count(word) >= 3:
                rows.append(((not in_title, d["period"]["end"]), i))
        rows.sort()
        return [self._hit(i, 1.0, today) for _, i in rows[:k]]

    @staticmethod
    def _ends_between(d, lo, hi):
        p = d["period"]
        if p.get("title_closed") or not p.get("end"):
            return False
        return lo <= p["end"] <= hi

    def _open_list(self, today, k, allowed, window, by_deadline=False):
        """주제 없이 '지금 신청 받는 것'을 물을 때: 진행 중 → 곧 시작 순, 마감이 빠른 것부터.
        by_deadline: 마감일 범위로 이미 걸러진 글(allowed)을 마감 빠른 순으로 모두 돌려준다."""
        rows = []
        for i, d in enumerate(self.docs):
            if allowed is not None and i not in allowed:
                continue
            st = status(d["period"], today)
            end, start = d["period"]["end"], d["period"]["start"]
            if by_deadline and end and st != "closed":
                rows.append(((False, end), i))
            elif st == "open" or (st == "upcoming" and start and (start - today).days <= 7):
                if window and (end - today).days > window:
                    continue
                rows.append(((st != "open", end), i))
        rows.sort()
        return [self._hit(i, 1.0, today) for _, i in rows[:k]]

    def _search(self, question, k, today, allowed, intent):
        exchange = asks_exchange(question)
        ph = self.phonetic(question)
        question = expand(question) + (" " + ph if ph else "")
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
            if not exchange and _EXCHANGE_TITLE.search(d["title"] or ""):
                s *= EXCHANGE_FACTOR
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


def fuse_many(lists, k, c=6):
    """여러 검색 결과를 순위로 합친다. lists: [(가중치, 결과목록), …]"""
    score, hit = {}, {}
    for w, lst in lists:
        for r, h in enumerate(lst):
            key = (h["board"], h["post_id"])
            score[key] = score.get(key, 0.0) + w / (c + r)
            hit.setdefault(key, h)
    return [hit[key] for key in sorted(score, key=score.get, reverse=True)[:k]]


def fuse(a, b, k, wb=1.2, c=6):
    """두 검색 결과(원래 질문 / 다시 쓴 낱말)를 순위로 합친다 (RRF: 1/(c+순위)를 더함, 어느 쪽 점수 크기에도 안 휘둘림).
    둘 다에서 위쪽인 글이 가장 위로, 한쪽에서만 아주 위쪽인 글도 상위에 남는다."""
    score, hit = {}, {}
    for w, lst in ((1.0, a), (wb, b)):
        for r, h in enumerate(lst):
            key = (h["board"], h["post_id"])
            score[key] = score.get(key, 0.0) + w / (c + r)
            hit.setdefault(key, h)
    return [hit[key] for key in sorted(score, key=score.get, reverse=True)[:k]]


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
