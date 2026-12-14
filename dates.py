# -*- coding: utf-8 -*-
"""공지 글에서 '신청(접수·모집) 기간'을 자동으로 찾아내고, 오늘 기준으로
진행 중 / 시작 전 / 마감 인지 판단한다. AI 를 쓰지 않는 규칙 기반이라 공짜이고 빠르다.

왜 필요한가
- "지금 신청 가능한 공모전 알려줘", "일주일 안에 마감되는 거 뭐 있어?" 같은 질문은
  글자 겹침 검색만으로는 '마감된 옛 공지'와 '지금 열린 공지'를 구분하지 못한다.
- 그래서 공지마다 신청 기간을 미리 뽑아 두고, 검색과 AI 답변에 함께 넘긴다.

한계 (자동 추정이라 틀릴 수 있음)
- 날짜가 문장 속에 아주 제각각으로 적힌 글, 표가 깨진 글은 못 찾을 수 있다 → status='unknown'.
- AI 에게는 '자동 추정'이라고 밝혀서 넘기고, 본문 날짜를 우선하라고 시킨다.
"""
import re
from datetime import date, timedelta

# 날짜 모양들. (연도 있음) 2026. 12. 4. / 2026-12-04 / 2026년 12월 4일 / 2026.12.04
_FULL = re.compile(r"(20\d{2})\s*[.\-/년]\s*(\d{1,2})\s*[.\-/월]\s*(\d{1,2})(?!\d)")
# 날짜 뒤에 오면 날짜가 아닌 것 (평점 3.5 이상, 1/2 배 등)
_NOT_DATE_AFTER = r"(?!\d|\s*(?:이상|이하|미만|초과|점|학점|%|배|선|학기|만\s*원|원|명|회|시간))"
# (연도 없음) 12. 18. / 12월 18일 / 12/16 / 12.16
_SHORT = re.compile(r"(?<![\d.])(\d{1,2})\s*(?:월\s*(\d{1,2})\s*일|[./]\s*(\d{1,2})" + _NOT_DATE_AFTER + ")")
# 범위 끝에 일(日)만 적은 경우: 2027.01.07.(목) ~ 11(월) / 02. 03.(수) ~ 04.(목)
_TILDE_DAY = re.compile(r"~\s*(\d{1,2})\s*(?:일|\.)?\s*\(")

# 신청 기간을 말하는 줄의 단서
_APPLY = re.compile(r"신청|접수|모집|응모|공모\s*기간|제출\s*기[간한]|지원\s*기[간한]|지원\s*마감|등록\s*기간|기한|마감|까지")
# 확실히 '신청 기간'을 말하는 줄 (신청기간: / 접수 기한 / 모집기간 등)
_STRONG = re.compile(r"(신청|접수|모집|응모|공모|지원|추천)\s*(기간|기한|마감|일정|일)|(신청|접수|모집|응모)\s*[:：|]")
# 신청이 아니라 다른 일정을 말하는 줄 (이 말만 있고 신청 단서가 약하면 뺀다)
_OTHER = re.compile(r"발표|결과|심사|면접|운영\s*기간|활동\s*기간|교육\s*기간|강의\s*기간|행사|일시|시상|워크숍|워크샵|수업|개강|종강|훈련|시험일")
# 다른 신청(수강신청 등)을 말하는 줄: 이 공지의 주된 신청 기간이 아닐 수 있다
_SIDE = re.compile(r"수강\s*(지도|상담|\(장바구니\))?\s*신청|장바구니|학자금|대출")
# 제목에 이미 마감이라고 적힌 경우
_TITLE_CLOSED = re.compile(r"(모집|접수|신청)\s*(조기\s*)?마감|조기\s*마감|마감\s*되었|\(\s*마감\s*\)")


def _mk(y, m, d):
    try:
        return date(int(y), int(m), int(d))
    except ValueError:
        return None


def _dates_in(line: str, year: int, posted: date):
    """한 줄에서 날짜들을 순서대로 뽑는다. 연도 없는 날짜는 앞에 나온 연도(없으면 게시 연도)를 쓴다."""
    out, spans = [], []
    for m in _FULL.finditer(line):
        dt = _mk(*m.groups())
        if dt:
            out.append((m.start(), dt))
            spans.append((m.start(), m.end()))
    for m in _SHORT.finditer(line):
        if any(a <= m.start() < b for a, b in spans):
            continue
        mo, d1, d2 = m.groups()
        prev = [x for p, x in sorted(out) if p < m.start()]
        y = prev[-1].year if prev else year
        dt = _mk(y, mo, d1 or d2)
        if not dt:
            continue
        # 앞의 날짜보다 이르면(12월 → 1월) 다음 해로 넘어간 것
        if prev and dt < prev[-1] - timedelta(days=60):
            dt = _mk(dt.year + 1, dt.month, dt.day) or dt
        elif not prev and posted and dt < posted - timedelta(days=90):
            nxt = _mk(dt.year + 1, dt.month, dt.day)
            if nxt and nxt <= posted + timedelta(days=200):  # 게시 후 반년 안쪽일 때만 다음 해로 본다
                dt = nxt
        out.append((m.start(), dt))
        spans.append((m.start(), m.end()))
    for m in _TILDE_DAY.finditer(line):
        if any(a <= m.start(1) < b for a, b in spans):
            continue
        prev = [x for p, x in sorted(out) if p < m.start()]
        if prev:
            dt = _mk(prev[-1].year, prev[-1].month, m.group(1))
            if dt and dt >= prev[-1]:
                out.append((m.start(), dt))
    out.sort()
    return [dt for _, dt in out], year


def apply_period(title: str, text: str, posted_at: str):
    """공지 하나의 신청 기간을 추정한다.
    돌려주는 값: {"start": date|None, "end": date|None, "title_closed": bool} (못 찾으면 start/end 가 None)

    규칙: '신청기간:' 처럼 확실한 줄 중 맨 처음 것을 이 공지의 신청 기간으로 본다 (공지는 보통
    주된 신청 기간을 먼저 적고, 뒤에 발표·수강신청 같은 다른 일정을 적는다). 확실한 줄이 없으면
    '까지·마감' 같은 약한 단서가 있는 줄 중 맨 처음 것을 쓴다.
    """
    try:
        posted = date.fromisoformat(posted_at)
    except (TypeError, ValueError):
        posted = None
    year = posted.year if posted else date.today().year
    text = re.sub(r"\(그림\s*\d+\s*/\s*\d+\)", " ", text or "")  # 그림 글자 읽기 표시 '(그림 1/2)'는 날짜 아님
    lines = [title or ""] + text.split("\n")
    strong, weak = [], []
    for i, line in enumerate(lines[:400]):
        if not _APPLY.search(line):
            continue
        if _OTHER.search(line) and not re.search(r"신청|접수|모집|응모|마감|기한", line):
            continue
        ds, _ = _dates_in(line, year, posted)
        if not ds:
            # '접수기간' 다음 줄(표 칸)에 날짜가 적힌 경우: 다음 2줄 중 날짜가 처음 나오는 줄
            for j in range(i + 1, min(i + 3, len(lines))):
                nxt = lines[j]
                if _OTHER.search(nxt) or (_APPLY.search(nxt) and j > i + 1):
                    break
                ds, _ = _dates_in(nxt, year, posted)
                if ds:
                    if nxt.rstrip().endswith("~") and j + 1 < len(lines):  # 끝 날짜가 다음 줄에
                        ds += _dates_in(lines[j + 1], ds[-1].year, posted)[0]
                    break
        if posted:
            ds = [d for d in ds if posted - timedelta(days=30) <= d <= posted + timedelta(days=400)]
        if ds:
            is_title = i == 0 and re.search(r"신청|모집|접수|마감|까지", line)
            if (is_title or _STRONG.search(line)) and not _SIDE.search(line):
                strong.append(ds)
            elif re.search(r"신청|접수|모집|응모|제출|마감|기한", line):  # '까지'만 있는 줄(설문 기간 등)은 안 씀
                weak.append(ds)
        for m in _FULL.finditer(line):  # 연도 추적: 이 줄에 연도가 있으면 다음 줄부터 그 연도 기준
            year = int(m.group(1))
    res = {"start": None, "end": None, "title_closed": bool(_TITLE_CLOSED.search(title or ""))}
    # 약한 단서만 있으면 '~'로 이어진 기간(날짜 2개 이상)을 하나짜리 날짜보다 먼저 본다
    weak.sort(key=lambda ds: len(ds) < 2)
    pick = (strong or weak or [None])[0]
    if pick:
        res["end"] = max(pick)
        res["start"] = min(pick) if len(pick) >= 2 else None
    return res


def status(period: dict, today: date) -> str:
    """open: 진행 중 / upcoming: 시작 전 / closed: 마감 / unknown: 기간을 못 찾음"""
    if period.get("title_closed"):
        return "closed"
    end, start = period.get("end"), period.get("start")
    if not end:
        return "unknown"
    if end < today:
        return "closed"
    if start and start > today:
        return "upcoming"
    return "open"


def describe(period: dict, today: date) -> str:
    """AI 에게 보여 줄 한 줄 설명. 예: '신청 기간(자동 추정): 2026-12-07 ~ 2026-12-16 → 진행 중, 마감까지 4일'"""
    st = status(period, today)
    if st == "unknown":
        return ""
    s, e = period.get("start"), period.get("end")
    rng = f"{s.isoformat() if s else ''} ~ {e.isoformat() if e else ''}".strip()
    if st == "closed":
        tail = "마감" + (" (제목에 마감 표시)" if period.get("title_closed") else "")
    elif st == "upcoming":
        tail = f"시작 전 (시작까지 {(s - today).days}일)"
    else:
        left = (e - today).days
        tail = "진행 중, 오늘 마감" if left == 0 else f"진행 중, 마감까지 {left}일"
    return f"신청 기간(자동 추정): {rng} → {tail}"


# ---- 질문 쪽: '지금 신청 가능한 것'을 묻는 질문인지 알아보기 ----
_OPEN_Q = re.compile(r"현재|지금|요즘|요새|아직|진행\s*중|신청\s*가능|모집\s*중|접수\s*중|받고\s*있|마감\s*(되는|임박|앞둔)|"
                     r"이번\s*주|다음\s*주|일주일|며칠\s*안|곧\s*마감|열려\s*있|열린")
_WINDOW_Q = re.compile(r"(이번\s*주|일주일|7일|며칠|곧)")
# 날짜 질문에서 주제와 상관없는 말 (검색어에서 뺀다)
OPEN_STOP = ["현재", "지금", "요즘", "요새", "아직", "진행중", "진행 중", "신청 가능한", "신청가능한", "신청 가능", "신청가능",
             "모집 중", "모집중", "접수 중", "접수중", "받고 있는", "받고있는", "받고 있어", "받는", "할 수 있는", "할 수 있어",
             "할수있는", "할 수 있", "마감되는", "마감 임박", "앞으로", "일주일 안에", "일주일", "이번 주", "다음 주", "며칠 안에",
             "열려 있는", "열린", "신청이나", "신청", "모집", "접수", "마감", "가능한", "가능", "중에", "중인", "뭐 있어", "뭐있어",
             "거 뭐", "있는 거", "거", "뭐", "것", "들", "에서", "이나", "나", "하는", "있어", "알려줘", "알려 줘"]


def open_intent(question: str):
    """'지금 신청 가능한 것'을 묻는지, 묻는다면 며칠 안 마감만 원하는지(window)를 돌려준다."""
    q = question or ""
    if not _OPEN_Q.search(q):
        return None
    window = 7 if _WINDOW_Q.search(q) else None
    return {"window": window}
