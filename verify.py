# -*- coding: utf-8 -*-
"""답 속 숫자·날짜 자동 확인 (AI 를 부르지 않는 코드 검사, 0원).

AI 가 쓴 답에서 위험한 값(날짜·시각·금액·학점·점수·인원·퍼센트·전화번호)을 뽑아, AI 에게 보여 준 근거 글(공지 본문·그림 글자·첨부 글자·
코드가 계산해 넘긴 날짜 표)에 실제로 있는지 본다. 없으면 답 끝에 "원문에서 확인되지 않았어요" 한 줄을 붙인다(답을 지우거나 고치지는 않는다).

일부러 느슨하게 만든 점(정상 답을 깎아 먹는 오탐을 피하려고)
- 10 미만 정수(예: 3학점, 2명)는 검사하지 않는다. 소수(3.5)와 10 이상만 본다.
- 날짜는 '월·일 한 쌍'이 근거에 있거나, 오늘·질문 속 날짜·코드가 계산한 날짜와 같으면 통과.
- 근거 글 전체에서 숫자를 찾으므로, 다른 공지의 숫자와 우연히 같으면 통과한다(놓치는 쪽으로 기운다).
"""
import re
from datetime import date, timedelta

_UNIT = r"(?:만\s*원|천\s*원|억\s*원|원|학점|점|명|%|퍼센트|시간|분|개월|팀|회|km|㎞|kg|배)"
_NUM_UNIT = re.compile(r"(?<![\d.])(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)\s*(" + _UNIT + ")")
_PHONE = re.compile(r"\b0\d{1,2}-\d{3,4}-\d{4}\b")
_TIME = re.compile(r"(?<!\d)(\d{1,2}):(\d{2})(?!\d)")
_MD_KO = re.compile(r"(\d{1,2})\s*월\s*(\d{1,2})\s*일")
_MD_SL = re.compile(r"(?<![\d.])(\d{1,2})\s*[/.]\s*(\d{1,2})(?!\d|[/.]\s?\d|\s*학점)")  # 뒤에 점이 붙은 "11. 23.(월)"도 날짜로 읽는다
_YMD = re.compile(r"(20\d\d)\s*[.\-/년]\s*(\d{1,2})\s*[.\-/월]\s*(\d{1,2})")
_CITE = re.compile(r"\[\d+\]")


def _norm_num(s):
    s = s.replace(",", "")
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s


def _numbers(text):
    return {_norm_num(m) for m in re.findall(r"\d[\d,]*(?:\.\d+)?", text)}


def _dates(text):
    """글 속 (월, 일) 쌍들. '1월 7일~11일'·'01.07(목)~01.11(월)' 처럼 범위의 뒷날도 포함."""
    out = set()
    for m, d in _MD_KO.findall(text):
        out.add((int(m), int(d)))
    for m in re.finditer(r"(\d{1,2})\s*월\s*(\d{1,2})\s*일[^0-9월]{0,12}?[~∼\-–]\s*(?:(\d{1,2})\s*월\s*)?(\d{1,2})\s*일", text):
        out.add((int(m.group(3) or m.group(1)), int(m.group(4))))
    for _, m, d in _YMD.findall(text):
        out.add((int(m), int(d)))
    for m, d in _MD_SL.findall(text):
        if 1 <= int(m) <= 12 and 1 <= int(d) <= 31:
            out.add((int(m), int(d)))
    for m in re.finditer(r"(\d{1,2})\s*[./]\s*(\d{1,2})[^0-9~∼\-–]{0,6}[~∼\-–]\s*(?:(\d{1,2})\s*[./]\s*)?(\d{1,2})", text):
        mo = int(m.group(3) or m.group(1))
        if 1 <= mo <= 12:
            out.add((mo, int(m.group(4))))
    return out


def unsupported(answer, evidence, today=None, question=""):
    """답에 있고 근거에 없는 위험한 값들의 목록 (사람이 읽는 글자)."""
    ans = _CITE.sub("", answer or "")
    ev = (evidence or "") + "\n" + (question or "")
    ev_nums, ev_dates = _numbers(ev), _dates(ev)
    if today:
        # 오늘과 '이번 주·다음 주'의 시작·끝 날짜는 답이 기간을 풀어 말할 때 쓰는 값이라 근거에 없어도 된다
        monday = today - timedelta(days=today.weekday())
        for dt in [today] + [monday + timedelta(days=n) for n in (0, 4, 6, 7, 11, 13)]:
            ev_dates.add((dt.month, dt.day))
        ev_nums.update({str(today.year), str(today.month), str(today.day)})
    bad = []
    for m, d in sorted(_dates(ans)):
        if (m, d) not in ev_dates:
            bad.append(f"{m}월 {d}일")
    for t in _PHONE.findall(ans):
        if t.replace("-", "") not in re.sub(r"[^\d]", "", ev) and t not in ev:
            bad.append(t)
    for hh, mm in _TIME.findall(ans):
        if not re.search(rf"(?<!\d)0?{int(hh)}\s*:\s*{mm}(?!\d)|(?<!\d)0?{int(hh)}\s*시\s*{('' if mm == '00' else int(mm))}", ev) \
                and not (mm == "00" and re.search(rf"(?<!\d)0?{int(hh)}\s*시", ev)):
            bad.append(f"{hh}:{mm}")
    for num, unit in _NUM_UNIT.findall(ans):
        n = _norm_num(num)
        try:
            v = float(n)
        except ValueError:
            continue
        if v < 10 and "." not in n:
            continue
        if n in ev_nums:
            continue
        if unit.replace(" ", "") in ("만원", "천원", "억원"):  # '300만원' 은 근거에 '3,000,000원' 이나 '300만 원' 으로 있을 수 있다
            if str(int(v) * (10000 if unit[0] == "만" else 1000 if unit[0] == "천" else 100000000)) in ev_nums:
                continue
        bad.append(f"{num}{unit.replace(' ', '')}")
    seen, out = set(), []
    for b in bad:
        if b not in seen:
            seen.add(b)
            out.append(b)
    return out


NOTE = "\n\n※ 위 답의 일부 숫자·날짜({vals})는 제가 본 공지 글에서 확인되지 않았어요. 아래 공지 원문에서 꼭 다시 확인해 주세요."


def annotate(answer, evidence, today=None, question=""):
    """(표시를 붙인 답, 확인 안 된 값 목록)"""
    bad = unsupported(answer, evidence, today, question)
    if not bad:
        return answer, []
    return answer + NOTE.format(vals=", ".join(bad[:5])), bad
