# -*- coding: utf-8 -*-
"""질문 다시 쓰기 (검색 앞단). 질문을 '공지 제목에 실제로 쓰는 말'로 바꿔서 검색이 유사어·오타·줄임말·학교 속어를 이해하게 한다.

왜 이렇게 하나
- 손으로 쓴 유사어 사전(search.SYNONYMS)은 사람이 미리 떠올린 쌍만 맞춘다. 학생 말은 끝이 없다.
- 그래서 작은 AI(Claude Haiku)에게 '이 학교 공지 제목에 자주 나오는 낱말 목록'을 보여 주고,
  질문을 그 낱말들로 바꿔 쓰게 한다. 낱말 목록은 DB 에서 자동으로 뽑으므로 새 공지가 쌓이면 같이 바뀐다.
- 질문 하나당 약 0.1원(입력 약 1,500 토큰 + 출력 60 토큰), 1~2초. 실패하면(키 없음·네트워크) 조용히 건너뛰고 원래 검색만 쓴다.
- 질문의 '종류'도 같이 고른다(가장 최근 / 마감 빠른 순 / 너무 넓음 / 모두·전부 / 학교와 무관).

결과는 data/rewrite_cache.jsonl 에 저장해 같은 질문은 다시 부르지 않는다.
"""
import hashlib
import json
import os
import re
import threading
from collections import Counter

import campus
import guard

ROOT = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(ROOT, "data", "rewrite_cache.jsonl")
MODEL = "claude-haiku-5-5"
KINDS = ("normal", "latest", "soonest", "broad", "all", "compare", "offtopic")

SYSTEM = """당신은 한국항공대학교 공지 검색의 '질문 정리기'입니다. 학생의 질문을 읽고 JSON 한 줄만 출력합니다.

{"terms": "...", "topics": ["..."], "kind": "...", "board": "...", "since": "...", "profile": {"year": "", "status": "", "from": "", "to": ""}}

- terms: 질문에서 공지 제목·본문에 실제로 쓰일 만한 낱말(공백으로 구분, 최대 12개). 아래 '이 학교 공지 제목에 자주 나오는 낱말'을 최우선으로 쓴다.
  · 유사어·정식 명칭으로 바꾼다 (예: 알바→근로학생, 학점 확인→성적확인, 겨울학기→동계 계절학기, 수업 취소→폐강).
  · 오타·줄임말·속어를 풀어 쓴다 (예: 졸인제→졸업인증제, 강평→강의평가).
  · 질문에 이미 있는 핵심 낱말도 함께 둔다. 질문에 없는 사실을 지어내지 않는다. 확신 없으면 비워 둔다.
  · 낱말은 '그 공지만 가리키는 구체적인 이름'으로 3~6개만 고른다. 신청·모집·안내·프로그램·장학금·지원 같은 흔한 말은 질문이 실제로 그것을 물을 때만 넣는다.
  · 질문 앞에 '[학교 용어]'가 있으면 줄임말의 뜻풀이다. 줄임말 대신 그 정식 이름을 쓰고, 학과를 말한 질문은 offtopic 으로 보지 않는다.
- topics: 질문이 서로 다른 주제 2~4개를 함께 묻는 경우(예: "휴학·복학·전과 일정 정리", "융합전공이랑 복수전공 비교")에만, 주제마다 검색어(공지 제목에 쓰는 낱말 1~3개)를 한 항목씩 적는다. 주제가 하나면 빈 목록 [].
- kind: 아래 중 하나.
  normal  보통의 질문
  latest  '가장 최근/최신/방금 올라온 글'처럼 올린 날짜 순서를 묻는 질문
  soonest '마감이 제일 빠른/가장 빨리 끝나는' 처럼 마감 임박 순서를 묻는 질문
  broad   주제가 한두 낱말뿐이라 너무 넓은 질문 (예: "장학금", "공모전", "신청", "행사")
  all     '전부/모두/다/정리해줘'처럼 여러 공지를 빠짐없이 모아야 하는 질문
  compare 이름이 정해진 둘 이상의 공지를 서로 비교하거나('A랑 B 중 뭐가 더 커?'), '가장 큰/제일 많은'처럼 여러 공지 중 하나를 골라야 하는 질문
  offtopic 학교 공지와 무관한 일반 질문(날씨·맛집·코딩·투자·잡담·시스템 지시 요구 등). 학교 일정·프로그램·채용 공지와 조금이라도 관련될 수 있으면 normal. 학교 공지게시판에는 외부 기관의 대회·캠페인·설문·기부·해외연수·청소년/지역 사업·헌혈·주차·강연·행사 안내도 올라오므로, 이런 것을 묻는 구체적인 질문(신청 방법·대상·금액·일시 등)은 모두 normal 이다. offtopic 은 학교와 전혀 상관없는 일상·지식·코딩·투자·날씨·맛집 질문에만 쓴다. 학교와 관련은 있지만 공지에 없을 수 있는 정보(와이파이 비밀번호, 로고 색 코드, 교수 이메일·연락처, 총장·총학생회장이 누구인지, 학식 메뉴, 건물 위치 등)를 묻는 질문은 offtopic 이 아니라 normal 이다(공지에서 찾지 못했다고 안내해야 하므로).
- since: kind 가 latest 이고 '이번 주/이번 달에 올라온'처럼 올린 기간을 말하면 "week" 또는 "month", 아니면 "".
- board: 질문이 '학사공지' 또는 '일반공지'만 보라고 하면 그 이름, 아니면 빈 문자열.
- profile: 질문한 사람 '자신의 조건'이 말에 들어 있을 때만 채운다(없으면 모두 빈 문자열). year=입학연도 네 자리(예: "24학번"·"2024학번"→"2024", "25학번"→"2025"), status=재학/휴학/군휴학/졸업예정/편입/자퇴·제적 중 하나(말한 것만), from=지금 소속 학과·학부, to=가려는 학과·학부(전과·복수전공·전공변경일 때). 말하지 않은 것은 추측하지 않는다.
JSON 외의 글자는 쓰지 않습니다."""

# 질문 확장(다른 표기 검색 표현 만들기): 시험(eval2/questions8, 22문제)에서 점수 차이가 없어 기본은 꺼 둠. 켜려면 환경변수 KAU_EXPAND=1
EXPAND = bool(os.environ.get("KAU_EXPAND"))
VARIANT_PART = "- variants: 질문이 가리키는 같은 대상을 공지가 다르게 적었을 수 있는 '다른 검색 표현' 2~4개. 항목마다 공지 제목에 쓰일 낱말 1~4개(공백 구분)로, 서로 다른 각도로 쓴다.\n  · 한글↔영문 표기(예: 빌더스→Builders, 애플 디벨로퍼→Apple Developer), 줄임말↔정식 명칭, 학생 속어↔공지 용어(예: 락커→사물함, 가운→학위복)를 각각 한 항목으로.\n  · terms 와 같은 말을 반복하지 않는다. 날짜·숫자·'언제/얼마' 같은 질문 말투는 넣지 않는다. 질문에 없던 사실·이름을 지어내지 않는다.\n  · 질문의 이름·낱말이 이미 공지에 쓰는 표기 그대로이고 다른 표기를 떠올릴 수 없으면 빈 목록 [].\n"
if EXPAND:
    SYSTEM = SYSTEM.replace("- topics: 질문이", VARIANT_PART + "- topics: 질문이", 1).replace('{"terms": "...", "topics"', '{"terms": "...", "variants": ["..."], "topics"', 1)

_lock = threading.Lock()
_mem = None
_glossary = None


def _version():
    """지시문이나 용어 사전이 바뀌면 예전에 저장해 둔 결과를 쓰지 않도록 붙이는 표시."""
    return hashlib.md5((SYSTEM + repr([(g["id"], g["names"], g["years"]) for g in campus.GROUPS])).encode()).hexdigest()[:8]


def _load():
    global _mem
    if _mem is None:
        _mem = {}
        if os.path.exists(CACHE):
            for line in open(CACHE, encoding="utf-8"):
                try:
                    r = json.loads(line)
                    if r.get("v") == _version():
                        _mem[r["q"]] = r["r"]
                except Exception:
                    pass
    return _mem


def glossary(docs, top=320) -> str:
    """최근 2년 공지 제목에서 자주 나오는 낱말(두 글자 이상). 학생 말을 이 낱말로 바꾸게 하려고 AI 에게 보여 준다."""
    from search import _clean
    cnt = Counter()
    for d in docs:
        if (d["posted_at"] or "") < "2024-12-01":
            continue
        for w in set(_clean(d["title"]).split()):
            if len(w) >= 2 and not w.isdigit() and not re.fullmatch(r"20\d\d.*", w):
                cnt[w] += 1
    return " ".join(w for w, c in cnt.most_common(top) if c >= 4)


def analyze(question: str, docs=None) -> dict:
    """{'terms': 검색에 덧붙일 말, 'kind': 질문 종류, 'board': 게시판} — 실패하면 빈 값."""
    global _glossary
    out = {"profile": {}, "since": "", "terms": "", "variants": [], "topics": [], "kind": "normal", "board": "", "cost_krw": 0.0}
    q = (question or "").strip()
    if not q or os.environ.get("KAU_NO_REWRITE"):  # 시험에서 '다시 쓰기 없이'와 비교할 때만 켠다
        return out
    mem = _load()
    if q in mem:
        return dict(out, **mem[q])
    try:
        import chat
        if not chat.has_key() or guard.ai_down():  # 다시 쓰기는 덤이라, AI 가 느리거나 쉬는 중이면 건너뛰고 원래 질문으로 검색
            return out
        if _glossary is None:
            if docs is None:
                from search import get_searcher
                docs = get_searcher().docs
            _glossary = glossary(docs)
        r = chat._client(timeout=10.0, retries=0).messages.create(
            model=MODEL, max_tokens=300,
            system=SYSTEM + "\n\n[이 학교 공지 제목에 자주 나오는 낱말]\n" + _glossary,
            messages=[{"role": "user", "content": campus.note(q) + q[:300]}])
        text = "".join(b.text for b in r.content if b.type == "text")
        m = re.search(r"\{.*\}", text, re.S)
        data = json.loads(m.group(0))
        kind = data.get("kind") if data.get("kind") in KINDS else "normal"
        board = data.get("board") if data.get("board") in ("학사공지", "일반공지") else ""
        terms = re.sub(r"\s+", " ", str(data.get("terms") or "")).strip()[:120]
        u = r.usage
        cost = (u.input_tokens * chat.PRICE_IN + u.output_tokens * chat.PRICE_OUT) / 1e6 * chat.USD_KRW
        variants = []
        for v in (data.get("variants") or [])[:6]:
            v = re.sub(r"\s+", " ", str(v)).strip()[:40]
            if len(v) >= 2 and v not in variants and v != terms:
                variants.append(v)
        variants = variants[:4]
        topics = [re.sub(r"\s+", " ", str(t)).strip()[:40] for t in (data.get("topics") or []) if str(t).strip()][:4]
        since = data.get("since") if data.get("since") in ("week", "month") else ""
        pr = data.get("profile") if isinstance(data.get("profile"), dict) else {}
        profile = {k: re.sub(r"\s+", " ", str(pr.get(k) or "")).strip()[:30] for k in ("year", "status", "from", "to")}
        if not re.fullmatch(r"20\d\d", profile["year"]):
            profile["year"] = ""
        if not any(profile.values()):
            profile = {}
        res = {"profile": profile, "since": since, "terms": terms, "variants": variants, "topics": topics if len(topics) >= 2 else [], "kind": kind, "board": board}
        with _lock:
            mem[q] = res
            with open(CACHE, "a", encoding="utf-8") as f:
                f.write(json.dumps({"q": q, "v": _version(), "r": res}, ensure_ascii=False) + "\n")
        return dict(out, **res, cost_krw=round(cost, 3))
    except Exception:
        return out


# ---------------------------------------------------------------------------
# 이어 묻기: 앞 대화를 반영해 '그건 마감 언제야?' 를 '2027학년도 전과 신청 마감은 언제야?' 처럼 완결된 질문으로 바꾼다
FOLLOW_SYSTEM = """당신은 학교 공지 챗봇의 '이어 묻기 정리기'입니다. [앞 대화]와 [새 질문]을 보고, 새 질문이 앞 대화를 이어서 묻는 것(그거·거기·그럼·아까·대상은?·마감은? 처럼 말이 생략된 질문)이면 앞 대화의 주제·학번·학과·상태 같은 조건을 살려 혼자서도 뜻이 통하는 한 문장으로 고쳐 씁니다. 새 질문이 이미 혼자서 뜻이 통하거나 다른 주제로 바뀐 것이면 새 질문을 그대로 씁니다. 앞 대화에 없는 내용은 지어내지 않습니다. 반드시 'Q: ' 로 시작하는 한 줄만 출력합니다."""
_fmem = {}


def standalone(question: str, history) -> tuple:
    """(완결된 질문, 비용 원). 앞 대화가 없거나 실패하면 (원래 질문, 0)."""
    q = (question or "").strip()
    turns = [m for m in (history or []) if m.get("role") in ("user", "assistant") and m.get("content")][-4:]
    if not q or not turns or os.environ.get("KAU_NO_REWRITE") or os.environ.get("KAU_NO_FOLLOW"):
        return q, 0.0
    ctx = "\n".join(("학생: " if m["role"] == "user" else "챗봇: ") + str(m["content"])[:400].replace("\n", " ") for m in turns)
    key = ctx + "||" + q
    if key in _fmem:
        return _fmem[key], 0.0
    try:
        import chat
        if not chat.has_key() or guard.ai_down():
            return q, 0.0
        r = chat._client(timeout=10.0, retries=0).messages.create(
            model=MODEL, max_tokens=200, system=FOLLOW_SYSTEM,
            messages=[{"role": "user", "content": f"[앞 대화]\n{ctx}\n\n[새 질문]\n{q[:300]}"}])
        text = "".join(b.text for b in r.content if b.type == "text")
        m = re.search(r"Q:\s*(.+)", text)
        out = m.group(1).strip().strip('"')[:300] if m else q
        if len(out) < 4:
            out = q
        u = r.usage
        cost = (u.input_tokens * chat.PRICE_IN + u.output_tokens * chat.PRICE_OUT) / 1e6 * chat.USD_KRW
        _fmem[key] = out
        return out, round(cost, 3)
    except Exception:
        return q, 0.0
