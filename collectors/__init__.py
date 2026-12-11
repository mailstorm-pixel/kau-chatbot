# -*- coding: utf-8 -*-
"""수집할 게시판 목록. 새 사이트를 추가하면 여기에 한 줄 더 넣는다."""
from .kau_board import KauBoardCollector


def all_collectors():
    return {
        "notice": KauBoardCollector("일반공지", "notice.php", "s1101"),
        "acdnoti": KauBoardCollector("학사공지", "acdnoti.php", "s1201"),
    }
