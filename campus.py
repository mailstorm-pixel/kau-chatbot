# -*- coding: utf-8 -*-
"""학교 용어 사전: 학생들이 쓰는 줄임말(항우기·우기·전정·컴공 …)을 정식 학과 이름으로 이어 준다. AI 를 부르지 않는다(0원).

왜 필요한가
- 학생은 '우기 과사 어디야?'라고 묻지만 공지에는 '항공우주및기계공학부'라고 적혀 있어 글자가 하나도 안 겹친다.
- 같은 계열이라도 입학 연도에 따라 이름이 다르다(2024학년도 학과 분리, 2025학년도 전공제 개편). AI 가 이 관계를 모르면
  '컴공이 어느 학부인지 공지에 없어요' 같은 답을 한다.

근거 (수집한 공지에서 확인한 것만 넣는다. 새 줄임말도 공지나 재학생에게 확인한 뒤에 넣을 것)
- 학과 이름과 사무실 묶음: 학사공지 10928(2026-07 수강지도상담)·11550(2026-12 전과 안내)의 문의처 표
- 2024학번 학과 이름: 7413(2023-11)·7574(2024-01), 2025학번부터의 전공: 11550 의 '2025학년도 학사구조 개편'
- 줄임말: 항우기·항전정·항교물·항교물법 10959·11554, 스드공·소학·AI자율 6434, 자전·운항·항경대 11444, DDC 11155, 소프트 10959·11554
- 우기·전정·컴공, 항운·항경, 건물(곽관·학관·긱사), 과목(공수·물실·디논·확랜·기디실): 재학생 확인(2026-12-26). 소프트웨어학과를 '컴공과'라고 부른 예: 일반공지 6613
- 연도별 이름은 공지에 이름이 나타난 때로 정리한 것이라, AI 에게도 참고용이라고 밝혀 넘긴다
"""
import re

# 줄임말 뒤에 붙을 수 있는 말. 짧은 줄임말은 이 말이 이어지거나 낱말이 끝날 때만 인정한다 ('배우기'·'안전정보'·'자전거'는 해당 없음)
_TAIL = (r"(?=$|[^가-힣]|(?:학부생|학과생|학생|학부|학과|전공|과사|과|생|인데|이고|이랑|이나|이야|이에요|예요|에서|에게|으로|하고|"
         r"부터|까지|는|은|이|가|를|을|의|에|도|만|로|랑|야|전과|복전|복수|부전|졸업|졸작|수강|사무실|행정실|교수|식당|편의점|몇\s*층|재수강|시험|신청)(?![거자]))")
_HEAD = r"(?:(?<![가-힣A-Za-z])|(?<=학번)|(?<=학년))"

# '우기'(비가 많이 오는 철)·'전정'(귀의 전정기관, 나무 전정)으로 쓴 질문은 학과로 보지 않는다
_RAIN = re.compile(r"장마|건기|강수|날씨|기후|여행|동남아|태국|베트남|비가|비\s*(?:오|많)|우산")
_VESTIBULE = re.compile(r"전정\s*(?:기관|신경|가위|작업|기능)|가지치기|어지럼|나무|정원")

GROUPS = [
    {"id": "항우기", "strong": ["항우기"], "weak": [("우기", _RAIN)],
     "names": ["항공우주및기계공학부", "항공우주공학과", "기계항공공학과"],
     "years": "2023학번까지 항공우주및기계공학부 / 2024학번 항공우주공학과·기계항공공학과 / 2025학번부터 공과대학의 우주공학·항공공학·기계공학·항공MRO전공"},
    {"id": "항전정", "strong": ["항전정"], "weak": [("전정", _VESTIBULE)],
     "names": ["항공전자정보공학부", "전기전자공학과", "컴퓨터공학과"],
     "years": "2023학번까지 항공전자정보공학부 / 2024학번 전기전자공학과·컴퓨터공학과 / 2025학번부터 AI융합대학의 반도체시스템·전자및항공전자·AI융합ICT전공"},
    {"id": "컴공", "strong": ["컴공"], "weak": [],
     "names": ["컴퓨터공학과", "컴퓨터공학전공"],
     "years": "2024학번 컴퓨터공학과 / 2025학번부터 AI융합대학 컴퓨터공학전공(소프트웨어학과와 같은 사무실). 학생들은 소프트웨어학과를 '컴공과'라고 부르기도 함"},
    {"id": "소학", "strong": [], "weak": [("소학", None), ("소프트", re.compile(r"소프트\s*(?:스킬|파워|렌즈|콘|드링크)"))],
     "names": ["소프트웨어학과"],
     "years": "2024학번까지 소프트웨어학과 / 2025학번부터 같은 사무실의 전공은 AI융합대학 인공지능전공·컴퓨터공학전공"},
    {"id": "스드공", "strong": ["스드공"], "weak": [], "names": ["스마트드론공학과"], "years": ""},
    {"id": "AI자율", "strong": [], "weak": [("AI자율", None), ("ai자율", None)], "names": ["AI자율주행시스템공학과"], "years": ""},
    {"id": "항교물", "strong": ["항교물법", "항교물"], "weak": [("교물", None)],
     "names": ["항공교통물류학부"],
     "years": "옛 이름은 항공교통물류우주법학부(항교물법) / 2024학번까지 항공교통물류학부 / 2025학번부터 항공·경영대학의 항공교통전공·물류전공"},
    {"id": "운항", "strong": [], "weak": [("운항과", None), ("항운", re.compile(r"노조|노동조합"))], "names": ["항공운항학과"], "years": ""},
    {"id": "자전", "strong": [], "weak": [("자전", re.compile(r"자전\s*(?:축|주기|속도)|공전|지구"))], "names": ["자유전공학부"], "years": ""},
    {"id": "항경대", "strong": ["항경대"], "weak": [], "names": ["항공·경영대학"], "years": ""},
    {"id": "항경", "strong": [], "weak": [("항경", None)], "names": ["항공경영학과", "항공경영전공"],
     "years": "2023학번까지 경영학부 / 2024학번 항공경영학과(경영학과와 별개) / 2025학번부터 항공·경영대학 항공경영전공"},
    {"id": "DDC", "strong": [], "weak": [("DDC", None), ("ddc", None)], "names": ["드림디자인칼리지"], "years": ""},
    # 건물·시설
    {"id": "곽관", "strong": ["곽관"], "weak": [], "names": ["과학관"], "years": ""},
    {"id": "학관", "strong": [], "weak": [("학관", None)], "names": ["학생회관"], "years": ""},
    {"id": "긱사", "strong": ["긱사"], "weak": [], "names": ["기숙사", "생활관"], "years": ""},
    # 과목 (뒤에 1·2가 붙기도 한다: 물실1, 공수2)
    {"id": "공수", "strong": [], "weak": [("공수", re.compile(r"공수\s*(?:교대|부대|훈련|병|작전)|특전|낙하|야구|축구|농구|태권|가라테"))],
     "names": ["공학수학"], "years": ""},
    {"id": "물실", "strong": [], "weak": [("물실", None)], "names": ["물리및실험"], "years": ""},
    {"id": "디논", "strong": ["디논"], "weak": [], "names": ["디지털논리회로"], "years": ""},
    {"id": "확랜", "strong": ["확랜"], "weak": [], "names": ["확률및랜덤변수"], "years": ""},
    {"id": "기디실", "strong": ["기디실"], "weak": [], "names": ["기초회로및디지털실험"], "years": ""},
]
for _g in GROUPS:
    _g["_strong"] = re.compile(_HEAD + "(?:" + "|".join(_g["strong"]) + ")") if _g["strong"] else None
    _g["_weak"] = [(re.compile(_HEAD + w + _TAIL), no) for w, no in _g["weak"]]

_OFFICE = re.compile(r"(?<![가-힣])과사(?=$|[^가-힣]|[가는에로도]|어디|전화|위치|번호)|(?<=[가-힣])과사(?=$|[^가-힣])")
OFFICE_WORDS = "학부(과) 사무실 연락처 위치 문의처"


def find(question: str) -> list:
    """질문에 쓰인 줄임말의 [(쓴 말, 묶음)]. 다른 뜻으로 쓴 말이나 다른 낱말의 일부는 빼고 돌려준다."""
    out = []
    for g in GROUPS:
        m = g["_strong"].search(question or "") if g["_strong"] else None
        if not m:
            for rx, exclude in g["_weak"]:
                m = rx.search(question or "")
                if m and exclude and exclude.search(question):
                    m = None
                if m:
                    break
        if m:
            out.append((m.group(0), g))
    return out


def official(question: str) -> str:
    """줄임말을 정식 이름으로 바꾼 검색용 문장. 바꿀 것이 없으면 ''."""
    q = question or ""
    for word, g in find(q):
        rx = g["_strong"] if g["_strong"] and g["_strong"].search(q) else next(r for r, _ in g["_weak"] if r.search(q))
        q = rx.sub(lambda m: " " + " ".join(g["names"]) + " ", q)
    q = _OFFICE.sub(" " + OFFICE_WORDS + " ", q)
    q = re.sub(r"\s+", " ", q).strip()
    return "" if q == re.sub(r"\s+", " ", question or "").strip() else q


def asks_office(question: str) -> bool:
    return bool(_OFFICE.search(question or ""))


def note(question: str) -> str:
    """AI 에게 넘길 용어 풀이. 줄임말이 없으면 ''."""
    lines = []
    for word, g in find(question):
        lines.append(f"- '{word}' = {', '.join(g['names'])}" + (f" ({g['years']})" if g["years"] else ""))
    if asks_office(question):
        lines.append("- '과사' = 학부(과) 사무실")
    return "[학교 용어]\n" + "\n".join(lines) + "\n\n" if lines else ""
