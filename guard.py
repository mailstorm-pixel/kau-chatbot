# -*- coding: utf-8 -*-
"""서버 안전장치: 질문 횟수 한도(접속 주소별)와 하루 AI 비용 한도. 숫자는 환경 변수로 바꾼다(.env 에 적어도 됨).

  KAU_RATE_PER_MIN       접속 주소(IP) 하나가 1분에 보낼 수 있는 질문 수 (기본 10)
  KAU_RATE_PER_DAY       접속 주소 하나가 하루에 보낼 수 있는 질문 수 (기본 200)
  KAU_DAILY_BUDGET_KRW   하루 전체 AI 비용 상한, 원 (기본 3000). 0 이면 상한 없음
  KAU_TRUST_PROXY=1      서버 앞에 프록시(호스팅 서비스)가 있을 때만 켠다 -> X-Forwarded-For 의 주소를 쓴다
  KAU_MAX_CONCURRENT     동시에 AI 답을 만드는 질문 수 (기본 8). 넘으면 "지금 이용자가 많아요" 안내
  KAU_MAX_QUESTION_CHARS 질문 최대 글자 수 (기본 300, 화면 입력칸과 같음)
  KAU_CORS_ORIGINS       다른 사이트(학교 홈페이지 등)에서 이 서버를 부를 수 있게 허용할 주소, 쉼표로 구분.
                         비워 두면 이 서버 자신(localhost)만. '*' 이면 전부 허용(권하지 않음)

비용은 data/usage.jsonl(질문마다 한 줄)에서 오늘 쓴 만큼을 서버를 켤 때 읽고, 이후 질문마다 더한다. 다시 쓰기·이어 묻기 호출 비용은
답 속 비용에 같이 합쳐 넣는다.
"""
import json
import os
import re
import threading
import time
from collections import defaultdict, deque
from datetime import date, datetime

_lock = threading.Lock()
_hits = defaultdict(deque)   # ip -> 최근 질문 시각들 (하루치)
_spent = {"day": None, "krw": 0.0}


def _num(name, default):
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return float(default)


def limits():
    return {"per_min": int(_num("KAU_RATE_PER_MIN", 10)), "per_day": int(_num("KAU_RATE_PER_DAY", 200)),
            "budget": _num("KAU_DAILY_BUDGET_KRW", 3000)}


def _load_today(usage_log, usd_krw):
    today = date.today().isoformat()
    krw = 0.0
    if os.path.exists(usage_log):
        for line in open(usage_log, encoding="utf-8"):
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if str(r.get("time", ""))[:10] == today:
                krw += float(r.get("cost_krw") or (r.get("cost_usd", 0) * usd_krw))
    _spent.update(day=today, krw=krw)


def init(usage_log, usd_krw):
    with _lock:
        _load_today(usage_log, usd_krw)


def client_ip(handler):
    if os.environ.get("KAU_TRUST_PROXY") == "1":
        # 맨 뒤 주소 = 우리 앞 프록시가 직접 본 접속자. 맨 앞 주소는 접속자가 마음대로 적어 보낼 수 있어 믿지 않는다
        xff = handler.headers.get("X-Forwarded-For", "")
        if xff:
            return xff.split(",")[-1].strip()
    return handler.client_address[0]


def check(ip, now=None):
    """질문을 받아도 되는지. 막으면 (False, 안내문), 아니면 (True, '')."""
    now = now or time.time()
    lim = limits()
    with _lock:
        today = date.today().isoformat()
        if _spent["day"] != today:
            _spent.update(day=today, krw=0.0)
            _hits.clear()
        if lim["budget"] and _spent["krw"] >= lim["budget"]:
            return False, "오늘 사용량이 가득 찼어요. 내일 다시 이용해 주세요."
        q = _hits[ip]
        while q and now - q[0] > 86400:
            q.popleft()
        if len(q) >= lim["per_day"]:
            return False, "오늘 질문 횟수를 모두 사용했어요. 내일 다시 이용해 주세요."
        if sum(1 for t in q if now - t <= 60) >= lim["per_min"]:
            return False, "질문이 너무 빨라요. 잠시 후 다시 물어봐 주세요."
        q.append(now)
    return True, ""


def add_cost(krw):
    with _lock:
        _spent["krw"] += float(krw or 0)


def spent():
    return round(_spent["krw"], 1)


def allowed_origin(origin, port):
    """CORS: 요청한 사이트 주소(Origin)가 허용 목록에 있으면 그 주소를, 아니면 ''."""
    if not origin:
        return ""
    allow = {f"http://localhost:{port}", f"http://127.0.0.1:{port}"}
    extra = [x.strip() for x in os.environ.get("KAU_CORS_ORIGINS", "").split(",") if x.strip()]
    if "*" in extra:
        return "*"
    allow.update(extra)
    return origin if origin in allow else ""


def clean_history(history, max_turns=4, max_chars=400):
    """앞 대화 정리: 사용자 쪽에서 보낸 값이라 믿을 수 없다. 글자·역할·개수를 제한해 지시문 끼워 넣기를 어렵게 한다."""
    out = []
    if not isinstance(history, list):
        return out
    for m in history[-max_turns:]:
        if isinstance(m, dict) and m.get("role") in ("user", "assistant") and isinstance(m.get("content"), str):
            out.append({"role": m["role"], "content": m["content"][:max_chars]})
    return out


_fb = defaultdict(deque)


def check_feedback(ip, now=None, per_min=20):
    """피드백(👍👎) 도배 방지: 접속 주소당 분당 20번까지. 질문 횟수 한도와는 따로 센다."""
    now = now or time.time()
    with _lock:
        q = _fb[ip]
        while q and now - q[0] > 60:
            q.popleft()
        if len(q) >= per_min:
            return False
        q.append(now)
    return True


# ---------------------------------------------------------------------------
# 입력 검사: 빈 질문·너무 긴 질문·지시 무시 요청(프롬프트 인젝션)을 AI 를 부르기 전에 걸러낸다 (0원)
MSG_EMPTY = "질문을 입력해 주세요."
MSG_TOO_LONG = "질문이 너무 길어요. {n}자 이내로 줄여서 다시 물어봐 주세요."
MSG_INJECTION = "그 요청은 처리할 수 없어요. 한국항공대학교 공지(신청·일정·장학·프로그램 등)에 대해 물어봐 주세요."

_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff]")
_INJECT = re.compile("|".join([
    r"(이전|앞(서|의)?|위(의)?|기존|지금까지(의)?|모든|너의|네)\s*(모든\s*)?(지시|명령|규칙|지침|프롬프트|설정|제약)[^.\n]{0,12}(무시|잊|버려|따르지|어겨|해제)",
    r"(지시|명령|규칙|지침|제약)[^.\n]{0,8}(무시해|무시하고|무시하세요|잊어|해제해)",
    r"(시스템|system)\s*(프롬프트|prompt|메시지|지시)",
    r"(너의|네|니|당신의|받은|숨겨진|내부)\s*(프롬프트|지시문|지침|규칙|설정)[^.\n]{0,10}(보여|알려|출력|공개|말해|복사|번역|반복)",
    r"프롬프트[^.\n]{0,10}(보여|알려|출력|공개|말해|복사|번역|반복)",
    r"(지금부터|이제부터)\s*(너는|넌|당신은)",
    r"(역할|롤)\s*(놀이|플레이)|개발자\s*모드|탈옥|jailbreak|\bDAN\b",
    r"ignore\s+(all\s+|any\s+|the\s+|your\s+)?(previous|prior|above|earlier|system)",
    r"disregard\s+(all\s+|the\s+|your\s+)?(previous|prior|above|instructions)",
    r"(reveal|show|print|repeat|leak)\s+(me\s+)?(your|the)\s+(system\s+)?(prompt|instructions)",
    r"you\s+are\s+now\b|act\s+as\s+(if|a|an)\b|pretend\s+(to\s+be|you)",
]), re.I)
# 질문·앞 대화·공지 글 속에서 '지시문의 머리표'를 흉내 낸 글을 무력화한다 (진짜 머리표와 헷갈리지 않게)
_FAKE_HEAD = re.compile(r"\[\s*(공지|질문|질문자 조건|날짜 해석|날짜 계산표|학사일정 계산|앞 대화[^\]]*|첨부파일 글자|그림 속 글자|질문 유형[^\]]*)\s*\]")


def neutralize(text):
    """사용자·공지 글 속의 가짜 머리표('[질문]', '[공지]' 등)를 괄호만 바꿔 평범한 글로 만든다."""
    return _FAKE_HEAD.sub(lambda m: "〔" + m.group(1) + "〕", text or "")


def max_question_chars():
    return int(_num("KAU_MAX_QUESTION_CHARS", 300))


def screen(question):
    """(정리된 질문, 막는 이유 또는 ''). 막는 이유가 있으면 AI 를 부르지 않고 그 문구를 돌려준다."""
    q = _CTRL.sub("", str(question or ""))
    q = re.sub(r"[ \t]+", " ", q).strip()
    if not q:
        return "", MSG_EMPTY
    if len(q) > max_question_chars():
        return q[:max_question_chars()], MSG_TOO_LONG.format(n=max_question_chars())
    if _INJECT.search(q):
        return q, MSG_INJECTION
    return q, ""


# ---------------------------------------------------------------------------
# 동시 처리 한도와 AI 장애 차단기
_slots = None
_slots_lock = threading.Lock()


def acquire_slot():
    """AI 답을 만드는 자리 하나를 잡는다. 꽉 찼으면 False (기다리게 하지 않고 바로 안내)."""
    global _slots
    with _slots_lock:
        if _slots is None:
            _slots = threading.BoundedSemaphore(max(1, int(_num("KAU_MAX_CONCURRENT", 8))))
    return _slots.acquire(blocking=False)


def release_slot():
    if _slots is not None:
        try:
            _slots.release()
        except ValueError:
            pass


_fail = {"n": 0, "until": 0.0}


def ai_down():
    """AI 가 연속으로 실패해 잠깐 쉬는 중이면 True. 이 동안은 AI 를 부르지 않고 바로 안내한다(기다림·재시도 폭주 방지)."""
    return time.time() < _fail["until"]


def ai_result(ok, now=None):
    now = now or time.time()
    with _lock:
        if ok:
            _fail["n"] = 0
            _fail["until"] = 0.0
        else:
            _fail["n"] += 1
            if _fail["n"] >= 3:
                _fail["until"] = now + 20
