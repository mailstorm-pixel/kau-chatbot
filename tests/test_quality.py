# -*- coding: utf-8 -*-
"""답변 품질 규칙 시험 (AI 키·공지 DB 없이 돈다): python3 -m unittest discover -s tests -v"""
import os
import sys
import unittest
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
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


if __name__ == "__main__":
    unittest.main()
