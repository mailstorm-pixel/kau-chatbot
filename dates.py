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
_QNA = re.compile(r"질의|질문|문의\s*접수")  # '질의 접수 ~ 10/23' 같은 질문 받는 기간은 신청 기간이 아니다
_OPEN_END = re.compile(r"~\s*(?![\d(])[^\s\d~][^\d]*$")  # '4.25.(월) ~ 행사 전까지' 처럼 끝 날짜 없이 말로만 끝나는 기간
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
    open_ended = set()  # 끝 날짜 없이 '~ 행사 전까지'로 끝나는 줄의 날짜 목록(id): 그 날짜는 시작일이지 마감일이 아니다
    for i, line in enumerate(lines[:400]):
        if not _APPLY.search(line):
            continue
        if _OTHER.search(line) and not re.search(r"신청|접수|모집|응모|마감|기한", line):
            continue
        if _QNA.search(line) and not re.search(r"신청|모집|응모|작품|원서", line):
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
        if len(ds) == 1 and _OPEN_END.search(line):
            open_ended.add(id(ds))
        if ds:
            is_title = i == 0 and re.search(r"신청|모집|접수|마감|까지", line)
            if (is_title or _STRONG.search(line)) and not _SIDE.search(line):
                strong.append(ds)
            elif re.search(r"신청|접수|모집|응모|제출|마감|기한", line):  # '까지'만 있는 줄(설문 기간 등)은 안 씀
                weak.append(ds)
        for m in _FULL.finditer(line):  # 연도 추적: 이 줄에 연도가 있으면 다음 줄부터 그 연도 기준
            year = int(m.group(1))
    res = {"start": None, "end": None, "title_closed": bool(_TITLE_CLOSED.search(title or "")), "approx": False}
    # 약한 단서만 있으면 '~'로 이어진 기간(날짜 2개 이상)을 하나짜리 날짜보다 먼저 본다
    weak.sort(key=lambda ds: len(ds) < 2)
    pick = (strong or weak or [None])[0]
    if not pick:  # 신청 기간이 없으면 '교육·운영 기간' 같은 일정 줄(날짜 2개 이상)이라도 쓴다 (예: 사이버교육 12.7~12.18)
        for line in lines[:400]:
            if re.search(r"일자|기간|일시|운영", line) and not re.search(r"발표|결과|심사|시상", line):
                ds, _ = _dates_in(line, year, posted)
                if posted:
                    ds = [d for d in ds if posted - timedelta(days=30) <= d <= posted + timedelta(days=400)]
                if len(ds) >= 2:
                    pick = ds
                    res["approx"] = True
                    break
    if pick and id(pick) in open_ended:  # 마감일을 알 수 없으니 시작일만 적는다 (마감으로 오인하지 않게)
        res["start"] = pick[0]
    elif pick:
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
    label = "교육·운영 일정(자동 추정, 신청 기간은 불명)" if period.get("approx") else "신청 기간(자동 추정)"
    return f"{label}: {rng} → {tail}"


# ---- 질문 쪽: '지금 신청 가능한 것'을 묻는 질문인지 알아보기 ----
_OPEN_Q = re.compile(r"현재|지금|요즘|요새|아직|진행\s*중|신청\s*가능|모집\s*중|접수\s*중|받고\s*있|마감\s*(되는|임박|앞둔)|"
                     r"이번\s*주|다음\s*주|일주일|며칠\s*안|곧\s*마감|열려\s*있|열린")
_WINDOW_Q = re.compile(r"(이번\s*주|일주일|7일|며칠|곧)")
# 날짜 질문에서 주제와 상관없는 말 (검색어에서 뺀다)
OPEN_STOP = ["현재", "지금", "요즘", "요새", "아직", "진행중", "진행 중", "신청 가능한", "신청가능한", "신청 가능", "신청가능",
             "모집 중", "모집중", "접수 중", "접수중", "받고 있는", "받고있는", "받고 있어", "받는", "할 수 있는", "할 수 있어",
             "할수있는", "할 수 있", "마감되는", "마감 임박", "앞으로", "일주일 안에", "일주일", "이번 주", "다음 주", "며칠 안에",
             "열려 있는", "열린", "신청이나", "신청", "모집", "접수", "마감", "가능한", "가능", "중에", "중인", "뭐 있어", "뭐있어",
             "거 뭐", "있는 거", "거", "뭐", "것", "들", "에서", "이나", "나", "하는", "있어", "알려줘", "알려 줘",
             "인", "되는", "하는데", "해야 하는", "해야하는", "있지", "있나", "정리해줘", "정리해 줘", "받는 거", "받는거"]


_DAY_WORD = {"오늘": 0, "내일": 1, "내일모레": 2, "모레": 2, "글피": 3, "그글피": 4}
_DL_CUE = re.compile(r"마감|끝나|끝날|종료|까지|데드라인|기한")
_UNTIL = re.compile(r"까지|안에|이내|내로|중으로")  # '~까지' 류: 오늘부터 그 날까지 사이에 마감
_DAY_RE = re.compile(r"(내일모레|그글피|오늘|내일|모레|글피)\s*(까지|마감|안에|내로|중으로)?")
_WD = "월화수목금토일"
_PFX = r"(다다음|다음|담|이번|차)"
# 요일: '일요일', '이번 주 수요일', '다음주 금요일', '다다음 주 월요일' (토요일반 같은 이름은 제외)
_WEEKDAY_RE = re.compile(r"(?:" + _PFX + r"\s*주\s*(?:의\s*)?)?([월화수목금토일])요일(?!\s*반)")
_WEEKEND_RE = re.compile(r"(?:" + _PFX + r"\s*)?주말")
_WEEK_RE = re.compile(r"(다다음|다음|담|이번|차)\s*주(?!말)")
# 며칠 뒤/안: 3일 뒤, 사흘 뒤, 일주일 뒤, 2주 뒤, 열흘 안에, 한 달 뒤 ('12월 20일 내' 같은 날짜는 제외)
_KDAY = {"하루": 1, "이틀": 2, "사흘": 3, "나흘": 4, "닷새": 5, "엿새": 6, "이레": 7, "여드레": 8, "아흐레": 9,
         "열흘": 10, "보름": 15, "일주일": 7, "이주일": 14, "한달": 30}
_NDAYS_RE = re.compile(r"(?<![\d월])(?<!월\s)(\d{1,3}|하루|이틀|사흘|나흘|닷새|엿새|이레|여드레|아흐레|열흘|보름|일주일|이주일|한\s*달)"
                       r"\s*(일|주일|주)?\s*(안|이내|내(?!일)|뒤|후)")
# 달/월의 부분: 이번 달 말, 다음 달 초, 1월 중순, 내년 1월 (N월 N일은 제외)
_MP_RE = re.compile(r"(?:(다다음|다음|담|이번)\s*달|(내년\s*)?(\d{1,2})\s*월(?!\s*\d))\s*(초|상순|중순|중|하순|말)?")
_MONTH_RE = re.compile(r"이번\s*달|이달")
_YEAR_RE = re.compile(r"크리스마스|연말|연내|올해")
_DATE_RE = re.compile(r"(\d{1,2})\s*월\s*(\d{1,2})\s*일|(?<![\d.])(\d{1,2})\s*[./]\s*(\d{1,2})(?![\d.])")
# 질문에서 시간 표현만 떼어 낸다 (남은 말이 주제 검색어)
TIME_WORDS = re.compile(r"(?:다다음|다음|담|이번|차)\s*주\s*(?:의\s*)?[월화수목금토일]요일|[월화수목금토일]요일|(?:다다음|다음|담|이번|차)?\s*주말|"
                        r"그글피|내일모레|오늘|내일|모레|글피|하루|이틀|사흘|나흘|닷새|엿새|이레|열흘|보름|"
                        r"(?:다다음|다음|담|이번)\s*달\s*(?:초|중순|말)?|이달|(?:내년\s*)?\d{1,2}\s*월\s*(?:초|중순|말)?|"
                        r"크리스마스|연말|연내|올해|내년|이번\s*주|다음\s*주|다다음\s*주|"
                        r"\d{1,3}\s*(?:일|주)\s*(?:안|이내|내|뒤|후)?|일주일|이주일|한\s*달|까지|마감|끝나는|끝나|이내|안에|뒤|후")


def _fmt(d: date) -> str:
    return f"{d.isoformat()}({_WD[d.weekday()]})"


def _month_end(y, m):
    return (date(y + (m == 12), m % 12 + 1, 1)) - timedelta(days=1)


def parse_when(question: str, today: date):
    """마감 날짜 범위를 묻는 질문이면 {"lo","hi","note"} 를, 아니면 None 을 돌려준다. (오늘=기준일)
    note 는 AI 와 사용자에게 알려 줄 '이렇게 해석했어요' 한 줄이다.
    - '내일 마감'·'일요일 마감'·'사흘 뒤 마감' → 그 하루.  '내일까지'·'일요일까지'·'3일 안에'·'이번 주 안에' → 오늘부터 그날까지.
    - 요일만 말하면(날짜·'이번 주' 없이) 오늘 이후 가장 가까운 그 요일, '이번 주 O요일'은 이번 주 월~일 중 그 요일."""
    q = question or ""
    if not _DL_CUE.search(q) or today is None:
        return None
    until = bool(_UNTIL.search(q))
    monday = today - timedelta(days=today.weekday())

    def rng(lo, hi, what):
        if lo > hi:
            lo, hi = hi, lo
        past = " — 이미 지난 날짜예요" if hi < today else ""
        txt = _fmt(lo) if lo == hi else f"{_fmt(lo)} ~ {_fmt(hi)}"
        return {"lo": lo, "hi": hi, "note": f"'{what}'은(는) 오늘({_fmt(today)}) 기준으로 마감일 {txt}{past}(으)로 해석함"}

    def upto(d, what):  # '~까지'면 오늘부터, 아니면 그 하루
        return rng(today, d, what) if until and d >= today else rng(d, d, what)

    m = _DAY_RE.search(q)
    if m:
        d = today + timedelta(days=_DAY_WORD[m.group(1)])
        return rng(today, d, m.group(0).strip()) if m.group(2) in ("까지", "안에", "내로", "중으로") else rng(d, d, m.group(1))
    m = _NDAYS_RE.search(q)
    if m:
        w = re.sub(r"\s", "", m.group(1))
        n = int(w) if w.isdigit() else _KDAY.get(w, 7)
        if m.group(2) == "주":
            n *= 7
        d = today + timedelta(days=n)
        window = m.group(3) in ("안", "이내", "내")
        return rng(today, d, m.group(0).strip()) if (window or until) else rng(d, d, m.group(0).strip())
    m = _WEEKDAY_RE.search(q)
    if m:
        idx = _WD.index(m.group(2))
        pfx = m.group(1)
        if pfx == "이번":
            d = monday + timedelta(days=idx)
        elif pfx in ("다음", "담", "차"):
            d = monday + timedelta(days=7 + idx)
        elif pfx == "다다음":
            d = monday + timedelta(days=14 + idx)
        else:  # 요일만: 오늘 이후 가장 가까운 그 요일 (오늘이 그 요일이면 오늘)
            d = today + timedelta(days=(idx - today.weekday()) % 7)
        return upto(d, m.group(0).strip())
    m = _WEEKEND_RE.search(q)
    if m:
        shift = {"다음": 7, "담": 7, "차": 7, "다다음": 14}.get(m.group(1), 0)
        sat = monday + timedelta(days=5 + shift)
        sun = sat + timedelta(days=1)
        if shift == 0 and sun >= today > sat:
            sat = today
        return rng(today, sun, m.group(0).strip()) if until else rng(sat, sun, m.group(0).strip())
    m = _WEEK_RE.search(q)
    if m:
        pfx = m.group(1)
        if pfx == "이번":
            return rng(today, monday + timedelta(days=6), "이번 주")
        if pfx == "다다음":
            return rng(monday + timedelta(days=14), monday + timedelta(days=20), "다다음 주")
        return rng(monday + timedelta(days=7), monday + timedelta(days=13), "다음 주")
    m = _YEAR_RE.search(q)
    if m:
        w, y = m.group(0), today.year
        if w == "크리스마스":
            d = date(y, 12, 25)
            if d < today:
                d = date(y + 1, 12, 25)
            return upto(d, w)
        if w == "연말" and not until:
            return rng(date(y, 12, 21), date(y, 12, 31), w)
        return rng(today, date(y, 12, 31), w)
    m = _MP_RE.search(q) if not _DATE_RE.search(q) else None
    # '1월 영어 클리닉 신청 마감까지…'처럼 월이 주제 이름일 수 있어서, 초·중순·말 없이 달만 말했으면 바로 뒤에 마감 말이 와야 쓴다
    if m and not m.group(4) and not re.match(r"\s*(?:에|중에?|안에|까지)?\s*(?:마감|끝나|끝날|종료|까지)", q[m.end():]):
        m = None
    if m:
        rel, nxt_year, mo, part = m.groups()
        if rel:
            k = {"이번": 0, "다음": 1, "담": 1, "다다음": 2}[rel]
            y, mo = today.year + (today.month - 1 + k) // 12, (today.month - 1 + k) % 12 + 1
        else:
            mo = int(mo)
            y = today.year + (1 if nxt_year else (1 if mo < today.month else 0))
        if 1 <= mo <= 12:
            last = _month_end(y, mo)
            lo, hi = {"초": (1, 10), "상순": (1, 10), "중": (11, 20), "중순": (11, 20), "말": (21, last.day),
                      "하순": (21, last.day)}.get(part, (1, last.day))
            lo, hi = date(y, mo, lo), date(y, mo, min(hi, last.day))
            if hi >= today and (until or (not part and lo <= today)):  # '까지'·'이번 달'은 오늘부터
                lo = today
            return rng(lo, hi, m.group(0).strip())
    if _MONTH_RE.search(q):
        return rng(today, _month_end(today.year, today.month), "이번 달")
    m = _DATE_RE.search(q)
    if m:
        mo, d = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))
        dt = _mk(today.year, mo, d)
        if dt and dt < today - timedelta(days=30):
            dt = _mk(today.year + 1, mo, d)
        if dt:
            return rng(dt, dt, m.group(0).strip())
    return None


def deadline_window(question: str, today: date):
    """마감일이 어느 날짜 범위인지 묻는 질문이면 (시작일, 끝일)을, 아니면 None 을 돌려준다. (자세한 규칙은 parse_when)"""
    w = parse_when(question, today)
    return (w["lo"], w["hi"]) if w else None


def open_intent(question: str, today: date = None):
    """'지금 신청 가능한 것'을 묻는지, 묻는다면 마감 범위(window=며칠 안, lo~hi=마감일 범위)를 돌려준다."""
    q = question or ""
    w = parse_when(q, today)
    dl = (w["lo"], w["hi"]) if w else None
    if not _OPEN_Q.search(q) and not dl:
        return None
    window = 7 if _WINDOW_Q.search(q) else None
    out = {"window": window, "lo": None, "hi": None}
    if dl:
        out["lo"], out["hi"] = dl
        out["window"] = (dl[1] - today).days
        out["note"] = w["note"]
    return out


# ---- 날짜 계산표: '며칠 남았어/며칠 뒤야' 질문은 계산을 AI 가 아니라 코드가 한다 ----
DAYCALC_Q = re.compile(r"며칠|몇\s*일|몇일|디데이|d-?day|남았|남음|남은|뒤야|뒤에|후야|전이야|지났|얼마나\s*(남|지났|걸)|몇\s*주|몇\s*개월", re.I)


def calc_table(docs, question: str, today: date, limit: int = 12):
    """글(제목·본문)에 나온 날짜마다 '오늘부터 +N일(요일)'을 계산해 한 줄씩 돌려준다.
    질문과 겹치는 말이 많은 줄의 날짜를 먼저 보여 준다. docs: [(번호, 제목, 본문, 게시일)]"""
    from search import grams  # 순환 import 피하려고 여기서
    qg = set(grams(re.sub(r"며칠|몇\s*일|남았어|남았|뒤야|\?", " ", question or "")))
    rows, seen = [], set()
    for n, title, body, posted_at in docs:
        try:
            posted = date.fromisoformat(posted_at)
        except (TypeError, ValueError):
            posted = None
        year = posted.year if posted else today.year
        for line in [title or ""] + (body or "").split("\n"):
            ds, _ = _dates_in(line, year, posted)
            for d in ds:
                if not (today - timedelta(days=30) <= d <= today + timedelta(days=500)) or (n, d, line[:30]) in seen:
                    continue
                seen.add((n, d, line[:30]))
                lg = set(grams(line))
                score = len(qg & lg) / (1 + len(qg) * 0.2)
                i = line.find(str(d.day))
                ctx = re.sub(r"\s+", " ", line).strip()[:60]
                rows.append((-score, n, d, ctx))
    rows.sort(key=lambda r: (r[0], r[1]))
    out, used = [], set()
    for _, n, d, ctx in rows:
        key = (n, d)
        if key in used:
            continue
        used.add(key)
        diff = (d - today).days
        rel = "오늘" if diff == 0 else (f"{diff}일 뒤" if diff > 0 else f"{-diff}일 전")
        out.append(f"· [{n}] {d.isoformat()}({_WD[d.weekday()]}) = 오늘 기준 {rel} ← \"{ctx}\"")
        if len(out) >= limit:
            break
    if not out:
        return ""
    return "[날짜 계산표] (프로그램이 오늘 날짜로 계산함. 며칠 남았는지·며칠 뒤인지는 이 표의 값만 쓰고 직접 계산하지 말 것. 질문이 묻는 일정에 해당하는 줄을 고를 것)\n" + "\n".join(out)
