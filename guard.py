# -*- coding: utf-8 -*-
"""서버 안전장치: 질문 횟수 한도(접속 주소별)와 하루 AI 비용 한도. 숫자는 환경 변수로 바꾼다(.env 에 적어도 됨).

  KAU_RATE_PER_MIN       접속 주소(IP) 하나가 1분에 보낼 수 있는 질문 수 (기본 10)
  KAU_RATE_PER_DAY       접속 주소 하나가 하루에 보낼 수 있는 질문 수 (기본 200)
  KAU_DAILY_BUDGET_KRW   하루 전체 AI 비용 상한, 원 (기본 3000). 0 이면 상한 없음
  KAU_TRUST_PROXY=1      서버 앞에 프록시(호스팅 서비스)가 있을 때만 켠다 -> X-Forwarded-For 의 주소를 쓴다
  KAU_CORS_ORIGINS       다른 사이트(학교 홈페이지 등)에서 이 서버를 부를 수 있게 허용할 주소, 쉼표로 구분.
                         비워 두면 이 서버 자신(localhost)만. '*' 이면 전부 허용(권하지 않음)

비용은 data/usage.jsonl(질문마다 한 줄)에서 오늘 쓴 만큼을 서버를 켤 때 읽고, 이후 질문마다 더한다. 다시 쓰기·이어 묻기 호출 비용은
답 속 비용에 같이 합쳐 넣는다.
"""
import json
import os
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
        xff = handler.headers.get("X-Forwarded-For", "")
        if xff:
            return xff.split(",")[0].strip()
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
