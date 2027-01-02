# -*- coding: utf-8 -*-
"""답변 품질 규칙 시험 (AI 키·공지 DB 없이 돈다): python3 -m unittest discover -s tests -v"""
import os
import sys
import unittest
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import campus  # noqa: E402
import chat  # noqa: E402
import verify  # noqa: E402
from search import asks_exchange  # noqa: E402

TODAY = date(2026, 12, 22)


class Verify(unittest.TestCase):
    def test_dotted_date_in_notice(self):  # 공지의 "11. 23.(월)" 표기를 못 읽어 맞는 답에 경고가 붙던 문제
        self.assertEqual(verify.unsupported("11/23(월)부터 11월 24일까지예요", "11. 23.(월) 09:00 ~\n11. 24.(화) 16:30", TODAY), [])

    def test_this_week_range(self):
        self.assertEqual(verify.unsupported("이번 주(12/21~12/27)에는 없어요", "공지", TODAY), [])

    def test_wrong_date_still_flagged(self):
        self.assertEqual(verify.unsupported("마감은 11월 25일이에요", "11. 23.(월) ~ 11. 24.(화)", TODAY), ["11월 25일"])


class Exchange(unittest.TestCase):
    def test_own_school(self):
        for q in ("수강정정 기간 알려줘", "항공대 수강신청 언제야", "최대 학점이 몇이야"):
            self.assertFalse(asks_exchange(q), q)

    def test_other_school(self):
        for q in ("학점교류 신청 기간", "인하대 계절학기 수강신청", "다른 학교에서 계절학기 듣기"):
            self.assertTrue(asks_exchange(q), q)


class Category(unittest.TestCase):
    def test_only_generic_questions(self):
        self.assertEqual(chat._category("장학금 신청 방법 알려줘"), "장학")
        self.assertEqual(chat._category("혁신인재장학금 신청 방법"), "")
        self.assertEqual(chat._category("수강정정 기간"), "")

    def test_same_term_last_year(self):
        self.assertEqual(chat._same_term_last_year(date(2026, 12, 22)), "2026학년도 1학기")
        self.assertEqual(chat._same_term_last_year(date(2027, 2, 1)), "2026학년도 1학기")
        self.assertEqual(chat._same_term_last_year(date(2027, 4, 1)), "2026학년도 2학기")


class ConfirmDate(unittest.TestCase):
    def test_confirming_questions(self):
        for q in ("AI융합전공 신청 서류 1월 15일까지 내면 되는 거지?", "전과 신청 1월 14일까지 맞아?", "휴학 신청 3월 29일까지야?", "복학 신청 내일까지 하면 돼?",
                  "창업동아리 신청 1월 6일까지지?", "학기재수 1월 26일 마감 맞지?"):
            self.assertTrue(chat.confirms_date(q), q)

    def test_list_questions_untouched(self):
        for q in ("내일까지 신청해야 하는 거 뭐 있지", "12월 20일까지 신청 받는 프로그램 알려줘", "이번 주 안에 끝나는 신청 알려줘", "오늘 마감하는 모집 있어?",
                  "내일까지 내면 되는 거 있어?", "모레 마감인 신청도 있어?", "3일 안에 마감되는 프로그램 있어?", "복수전공 신청 언제까지야?"):
            self.assertFalse(chat.confirms_date(q), q)


class Campus(unittest.TestCase):
    def ids(self, q):
        return [g["id"] for _, g in campus.find(q)]

    def test_department_abbreviations(self):
        for q, want in {"항우기 전과 조건": ["항우기"], "우기 과사 어디야": ["항우기"], "24학번우기인데 복전": ["항우기"], "전정 졸업요건": ["항전정"],
                        "전정이 어디 과야": ["항전정"], "컴공전과 돼?": ["컴공"], "컴공이랑 소학 차이": ["컴공", "소학"], "항교물법 졸업": ["항교물"],
                        "자전 전공 선택": ["자전"], "소프트 졸업요건": ["소학"], "항운 전과 토익": ["운항"], "항경 과사": ["항경"], "항경대 행정실": ["항경대"],
                        "곽관 어디야": ["곽관"], "학관식당 몇시까지": ["학관"], "긱사 신청": ["긱사"], "공수2 폐강됐어?": ["공수"], "물실1 재수강": ["물실"],
                        "디논이랑 확랜 같이 들어도 돼?": ["디논", "확랜"], "기디실 몇 학점": ["기디실"], "에융대 행정실": ["에융"], "에융 전과": ["에융"], "항물 졸업요건": ["항교물"],
                        "전자과 과사": ["전자과"], "비교원 견학": ["비교원"], "칼큘이랑 일물 재수강": ["일물", "칼큘"], "영커 분반": ["영커"],
                        "중간 언제야": ["중간"], "중간 범위 어디까지": ["중간"], "중간이랑 기말 비율": ["중간"], "중간은 언제부터": ["중간"], "학고 맞으면 어떻게 돼": ["학고"], "학고받으면 장학금": ["학고"],
                        "국장 신청 기간": ["국장"], "국장 2차 언제": ["국장"], "국장받으려면": ["국장"], "국근이랑 근장 차이": ["근장", "국근"], "조졸 조건": ["조졸"], "졸인제 토익": ["졸인제"], "졸인 신청": ["졸인제"],
                        "모토 신청": ["모토"], "공결 되나요": ["공결"], "학지팀 전화번호": ["학지팀"], "알티 지원": ["알티"], "확통 데베 폐강": ["데베", "확통"], "싸강 언제까지 들어야 해": ["싸강"]}.items():
            self.assertEqual(self.ids(q), want, q)

    def test_other_meanings_untouched(self):
        for q in ("요리 배우기 프로그램", "동남아 우기 여행", "장마랑 우기 차이", "안전정보 교육", "도전정신 공모전", "전정기관 이상", "자전거 등록",
                  "지구 자전 속도", "소학교 봉사", "항공기 정비", "결과사진 언제 나와", "통과사유", "과학관 위치", "서울영커리언스 인턴십", "비교 원가 분석", "일물산 견학",
                  "학기 중간에 휴학하면", "중간에 시험 못 보면", "중간보고서 제출", "공모전 중간 일정", "캡스톤 중간발표 언제", "중간시험 일정", "중간고사 언제", "학교 모토가 뭐야", "사무국장 신청", "국장님 특강 신청",
                  "졸인 간장 요리 신청", "선대 총장 기념", "학고재 견학", "교근 근육 운동", "공결함 검사", "작품 강평 시험", "현실 문제 해결 공모전", "마디 통증", "일화 소개", "창동역 셔틀", "학관련 문의", "공수처 견학", "공수부대 훈련", "항운노조 채용", "건물실내 온도", "소프트웨어 교육", "소프트 스킬 특강", "학과사무실 위치"):
            self.assertEqual(campus.official(q), "", q)
            self.assertEqual(campus.note(q), "", q)

    def test_office(self):
        self.assertIn("사무실", campus.official("전정 과사 전화번호"))
        self.assertIn("항공전자정보공학부", campus.official("전정 과사 전화번호"))


if __name__ == "__main__":
    unittest.main()


def _doc(pid, title):
    return {"board": "일반공지", "post_id": str(pid), "title": title, "body": "", "ocr": "", "attach": "", "images": [],
            "attachments": [], "posted_at": "2026-09-02", "department": "", "url": ""}


class EnglishTitles(unittest.TestCase):
    """영어로 적힌 공지 제목을 한글 발음으로 물어도 찾아야 한다 (예: '카우 빌드업' ↔ 'KAU Build-up')."""

    @classmethod
    def setUpClass(cls):
        from search import Searcher
        cls.S = Searcher([_doc(1, "[교수학습센터] 2026-2학기 KAU Build-up 프로그램 참여자 모집"),
                          _doc(2, "2026 빌드업 프로젝트 진로탐색 모둠활동 안내"),
                          _doc(3, "러닝 크루(Learning Crew) 멤버 모집"),
                          _doc(4, "장학금 신청 안내"), _doc(5, "수강신청 일정 안내")])

    def test_hyphenated_pair(self):  # 한글 제목에도 '빌드업'이 있어도 영어 제목 Build-up 을 같이 찾는다
        self.assertIn("build up", self.S.phonetic("빌드업 언제 모집해"))
        ids = [h["post_id"] for h in self.S.search("카우 빌드업 언제 모집해", k=3, today=TODAY)]
        self.assertIn("1", ids)

    def test_unrelated_not_added(self):
        self.assertEqual(self.S.phonetic("장학금 신청 방법"), "")

    def test_kau_synonym(self):
        from search import expand
        self.assertIn("kau", expand("카우 프런티어").split())


class ApplyPeriod(unittest.TestCase):
    def test_question_period_is_not_application_period(self):  # '질의 접수' 기간(10/20~10/23)이 작품 접수 기간보다 먼저 잡히던 문제
        import dates
        text = ("- 참가 등록 : 2026. 10. 20.(화) 10:00 ~ 2026. 11. 20.(금) 17:00 마감\n"
                "- 질의 접수 : 2026. 10. 20.(화) 10:00 ~ 2026. 10. 23.(금) 17:00 마감\n"
                "- 작품 접수 : 2026. 11. 2.(월) 10:00 ~ 2026. 11. 20.(금) 17:00 마감")
        p = dates.apply_period("아이디어 공모전 안내", text, "2026-10-20")
        self.assertEqual((p["start"], p["end"]), (date(2026, 11, 2), date(2026, 11, 20)))

    def test_open_ended_period_has_no_deadline(self):  # '4.25.(월) ~ 행사 전까지'의 시작일이 마감으로 잡히던 문제
        import dates
        p = dates.apply_period("전공데이 행사 안내", "□ 접수기간 : 2022.04.25.(월) ~ 학부(과)별 행사전 까지", "2022-04-20")
        self.assertEqual((p["start"], p["end"]), (date(2022, 4, 25), None))
        p = dates.apply_period("신청 안내", "신청기간 : 2026. 12. 1.(화) ~ 12. 20.(일) 17:00까지", "2026-11-30")
        self.assertEqual((p["start"], p["end"]), (date(2026, 12, 1), date(2026, 12, 20)))
