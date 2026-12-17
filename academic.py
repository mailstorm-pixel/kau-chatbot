# -*- coding: utf-8 -*-
"""학사일정 계산기. 공지에 정확한 날짜가 없는 질문(예: "종강 언제야?", "지금 몇 주차야?")에
공지 속 날짜들을 근거로 '추정'을 계산해 준다. 날짜 계산은 AI 가 아니라 이 코드가 한다.

근거로 쓰는 공지 (학기마다 자동으로 찾음, 특정 질문의 답을 넣어 둔 것이 아님)
- 학기 개시일: '수업일수 4주선(9월 28일)'에서 27일을 뺀 날,
  없으면 등록금 반환 기준표의 '학기 개시일부터 30일까지 | 2026.9.1.~' 줄
- 기말시험 기간: 제목에 '기말시험/기말고사'가 있는 공지의 '기간' 줄
- 중간시험 기간: 제목에 '중간시험/중간고사'가 있는 공지의 '기간' 줄
- 보강기간: 제목에 '보강'이 있는 공지의 '보강기간' 줄

계산 규칙: 한 학기는 16주. 1주차 = 개시일부터 7일. 16주차는 보강주차.
종강 추정 = 보강이 있는 수업은 보강기간 끝, 없는 수업은 기말시험이 끝나는 무렵(15주차 끝).
"""
import re
from datetime import date, timedelta

from dates import _FULL, _dates_in

WEEKS = 16
_SEM = re.compile(r"(20\d{2})\s*학년도\s*(?:제\s*)?([12])\s*학기")
_START_LINE = re.compile(r"(학기\s*)?개시일\s*부터\s*30\s*일")
_WEEK4 = re.compile(r"수업\s*일수\s*4\s*주\s*선?\s*\(?\s*([^)]*)\)?")
_INTENT = re.compile(r"종강|개강\s*(일|날|언제|은|이|했|한)|방학\s*(은|이)?\s*(언제|시작|며칠)|몇\s*주\s*차|주\s*차|"
                     r"학기\s*(가\s*)?(끝|마지막|언제\s*끝)|수업\s*(이\s*)?(끝|마지막|언제까지)|마지막\s*수업|보강\s*주")
# '며칠 남았어', '언제쯤', '다음 학기' 같은 말 + 학사일정 말이 함께 있으면 계산을 붙인다
_WHEN = re.compile(r"며칠\s*(남|뒤|후)|남았|D\s*-?\s*day|디데이|언제\s*쯤|대략|예상|다음\s*학기|내년|지난\s*학기")
_TOPIC = re.compile(r"시험|고사|보강|종강|개강|방학|주차|학기\s*(가|는|이)?\s*(시작|끝)")
# 학사일정 사건: 공지가 없을 때 쓰는 보통 주차 (지난해 같은 학기 공지가 있으면 그 주차를 쓴다)
EVENTS = [("mid", "중간시험", 8), ("final", "기말시험", 15), ("makeup", "보강기간", 16)]


def wants_calendar(question: str) -> bool:
    q = question or ""
    return bool(_INTENT.search(q) or (_WHEN.search(q) and _TOPIC.search(q)))


def _sem_of(d):
    m = _SEM.search(d["title"]) or _SEM.search((d["body"] + d.get("ocr", ""))[:300])
    return (int(m.group(1)), int(m.group(2))) if m else None


def _first_range(text, posted):
    """'기간' 이 들어간 줄에서 첫 날짜 범위(시작, 끝)를 찾는다."""
    lines = text.split("\n")
    for want_kw in (True, False):
        for line in lines:
            if want_kw and not re.search(r"기\s*간", line):
                continue
            year = posted.year
            m = _FULL.search(line)
            if m:
                year = int(m.group(1))
            ds, _ = _dates_in(line, year, posted)
            if len(ds) >= 2 and ds[1] >= ds[0]:
                return ds[0], ds[1]
    return None


def build(docs):
    """공지 목록에서 학기별 근거 날짜를 모은다. {(2026, 2): {"start": (date, doc), "final": ((d1, d2), doc), ...}}"""
    cal = {}
    for d in docs:
        sem = _sem_of(d)
        if not sem:
            continue
        try:
            posted = date.fromisoformat(d["posted_at"])
        except (TypeError, ValueError):
            continue
        text = d["body"] + "\n" + d.get("ocr", "")
        c = cal.setdefault(sem, {})
        # 학기 개시일
        for line in text.split("\n"):
            if _START_LINE.search(line):
                ds, _ = _dates_in(line, posted.year, posted)
                if ds and "start" not in c:
                    c["start"] = (ds[0], d)
            m = _WEEK4.search(line)
            if m and "start4" not in c:
                ds, _ = _dates_in(m.group(1) or line, posted.year, posted)
                if ds:
                    c["start4"] = (ds[0] - timedelta(days=27), d)
        title = d["title"]
        for key, pat in (("final", r"기말\s*(시험|고사)\s*(실시|일정|공고|기간)"),
                         ("mid", r"중간\s*(시험|고사)\s*(실시|일정|공고|기간)"), ("makeup", r"보강\s*기간")):
            if re.search(pat, title) and not re.search(r"강의\s*평가", title) and key not in c:
                rng = _first_range(text, posted)
                if rng:
                    c[key] = (rng, d)
    for c in cal.values():
        # '수업일수 4주선'은 수업 기준이라 더 믿을 만하다 (등록금 표의 개시일은 고쳐 적힌 경우가 있었음)
        if "start4" in c:
            c["start"] = c["start4"]
    return {k: v for k, v in cal.items() if "start" in v}


def _pick(cal, today, question=""):
    """질문이 가리키는 학기. 기본은 '이번 학기'(이미 시작한 학기 중 가장 최근 것).
    '다음 학기/내년' → 그다음 학기, '지난 학기' → 그 전 학기, '2027학년도 1학기' → 그 학기."""
    if not cal:
        return None
    keys = sorted(cal)
    started = [k for k in keys if cal[k]["start"][0] <= today]
    cur = started[-1] if started else keys[0]
    m = _SEM.search(question or "")
    if m and (int(m.group(1)), int(m.group(2))) in cal:
        return (int(m.group(1)), int(m.group(2)))
    nxt = (cur[0] + 1, 1) if cur[1] == 2 else (cur[0], 2)
    prv = (cur[0], 1) if cur[1] == 2 else (cur[0] - 1, 2)
    if re.search(r"다음\s*학기|내년", question or ""):
        return nxt if nxt in cal else cur
    if re.search(r"지난\s*학기", question or ""):
        return prv if prv in cal else cur
    return cur


def _fmt(d):
    return f"{d.month}월 {d.day}일({'월화수목금토일'[d.weekday()]})"


def _dday(d, today):
    n = (d - today).days
    return "오늘" if n == 0 else (f"{n}일 남음" if n > 0 else f"{-n}일 지남")


def facts(cal, today, ref, question=""):
    """AI 에게 넘길 계산 결과 글. ref(doc) -> 근거 번호 (chat.py 가 공지 목록에 넣고 번호를 매김)."""
    sem = _pick(cal, today, question)
    if not sem:
        return ""
    c = cal[sem]
    start, sdoc = c["start"]
    wk = lambda n: (start + timedelta(days=7 * (n - 1)), start + timedelta(days=7 * n - 1))
    how = "수업일수 4주선 날짜에서 27일을 뺀 날" if c.get("start4") else "등록금 반환표의 학기 개시일"
    lines = [f"[학사일정 계산] {sem[0]}학년도 {sem[1]}학기 (공지 날짜로 코드가 계산한 추정. 공식 학사일정이 아님)",
             f"- 오늘: {_fmt(today)}",
             f"- 학기 개시일(1주차 시작) 추정: {_fmt(start)} ({how}) [{ref(sdoc)}] · {_dday(start, today)}",
             "- 주차 (한 학기 16주, 16주차는 보강주차):"]
    lines += [f"  {n}주차 {_fmt(wk(n)[0])}~{_fmt(wk(n)[1])}" for n in range(1, WEEKS + 1)]
    n_today = (today - start).days // 7 + 1
    if 1 <= n_today <= WEEKS:
        lines.append(f"- 오늘은 {n_today}주차")
    prev_same = cal.get((sem[0] - 1, sem[1]))
    for key, name, default_week in EVENTS:
        if key in c:
            (a, b), d = c[key]
            n = (a - start).days // 7 + 1
            lines.append(f"- {name}(공지): {_fmt(a)}~{_fmt(b)}, 계산상 {n}주차 [{ref(d)}] · "
                         f"시작 {_dday(a, today)}, 끝 {_dday(b, today)}")
            continue
        # 공지가 없으면: 지난해 같은 학기에 몇 주차였는지 보고, 그것도 없으면 보통 주차로 예상
        week, basis = default_week, f"근거 공지 없음, 16주 학기의 {default_week}주차로 가정"
        if prev_same and key in prev_same:
            (pa, _), pd = prev_same[key]
            week = (pa - prev_same["start"][0]).days // 7 + 1
            basis = f"지난해 같은 학기에 {week}주차였음 [{ref(pd)}]"
        a, b = wk(week)
        lines.append(f"- {name}(공지 없음, 예상): {week}주차 {_fmt(a)}~{_fmt(b)} 무렵 ({basis}) · 시작 {_dday(a, today)}")
    w15, w16 = wk(15), wk(16)
    if "makeup" in c:
        b = c["makeup"][0][1]
        end_wo = c["final"][0][1] if "final" in c else w15[1]
        lines.append(f"- 종강 추정: 보강이 있는 수업은 보강기간 마지막 날 {_fmt(b)} 무렵, "
                     f"보강이 없는 수업은 기말시험이 끝나는 {_fmt(end_wo)} 무렵 · {_dday(b, today)}")
    else:
        lines.append(f"- 종강 추정: 15주차 끝 {_fmt(w15[1])} 무렵, 16주차(보강주차)에 보강이 있으면 {_fmt(w16[1])} 무렵")
    return "\n".join(lines)
