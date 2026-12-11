# -*- coding: utf-8 -*-
"""모든 수집기가 따르는 공통 형식.

새 사이트를 추가할 때는 BaseCollector 를 물려받아
  - list_page(page)   : 목록 한 페이지 -> ListItem 들
  - parse_detail(...) : 상세 HTML -> Notice
두 가지만 만들면 된다. 요청 간격·재시도·중복 건너뛰기는 여기와 run.py 가 맡는다.
"""
import hashlib
import time
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone, timedelta
from typing import List, Optional

import requests

KST = timezone(timedelta(hours=9))
USER_AGENT = "KAU-chatbot-notice-collector/0.1 (student contest project; 1 req/sec)"


@dataclass
class ListItem:
    """목록 페이지에서 얻는 한 줄 (상세 페이지를 열기 전 정보)."""
    board: str            # 게시판 이름 (예: 일반공지)
    post_id: str          # 글번호 (사이트 안에서 글을 구분하는 번호)
    url: str              # 원문 주소
    title: str = ""
    posted_at: str = ""   # YYYY-MM-DD
    pinned: bool = False  # 상단 고정 공지 여부


@dataclass
class Notice:
    """저장되는 공지 한 건."""
    source: str           # 사이트 이름 (예: kau.ac.kr)
    board: str
    post_id: str
    title: str
    posted_at: str
    department: str       # 작성 부서 (없으면 빈 칸)
    body: str             # 본문 텍스트
    attachments: List[dict] = field(default_factory=list)  # [{"name":..., "url":...}]
    images: List[dict] = field(default_factory=list)       # 본문 속 그림 [{"alt":..., "url":...}]
    url: str = ""
    collected_at: str = ""
    content_hash: str = ""
    pinned: bool = False

    def finalize(self):
        """수집 시각과 해시값을 채운다."""
        self.collected_at = datetime.now(KST).isoformat(timespec="seconds")
        self.content_hash = make_hash(self.title, self.body, self.attachments, self.images)
        return self

    def to_dict(self):
        return asdict(self)


def make_hash(title: str, body: str, attachments: List[dict], images: List[dict] = ()) -> str:
    """제목+본문+첨부 이름+본문 그림 주소로 지문(해시)을 만든다. 글이 고쳐지면 값이 바뀐다."""
    names = "|".join(a.get("name", "") for a in attachments)
    pics = "|".join(i.get("url", "") for i in images)
    raw = "\n".join([title.strip(), body.strip(), names, pics])
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class BaseCollector:
    source = ""          # 사이트 이름
    board = ""           # 게시판 이름
    delay = 1.0          # 요청 사이 대기(초)
    max_retries = 3      # 실패 시 재시도 횟수

    def __init__(self):
        self.session = requests.Session()
        self.session.headers["User-Agent"] = USER_AGENT
        self._last = 0.0

    # --- 사이트마다 만들어야 하는 부분 ---
    def list_page(self, page: int) -> List[ListItem]:
        raise NotImplementedError

    def parse_detail(self, item: ListItem, html: str) -> Notice:
        raise NotImplementedError

    def last_page(self) -> Optional[int]:
        """전체 페이지 수 (모르면 None: 빈 페이지가 나올 때까지 진행)."""
        return None

    # --- 공통 부분 ---
    def fetch(self, url: str) -> str:
        """1초 간격을 지키며 페이지를 받는다. 실패하면 최대 3번 다시 시도."""
        err = None
        for attempt in range(1 + self.max_retries):
            wait = self.delay - (time.time() - self._last)
            if wait > 0:
                time.sleep(wait)
            try:
                self._last = time.time()
                r = self.session.get(url, timeout=20)
                r.raise_for_status()
                r.encoding = r.encoding if r.encoding and r.encoding.lower() != "iso-8859-1" else "utf-8"
                return r.text
            except requests.RequestException as e:
                err = e
                if attempt < self.max_retries:
                    time.sleep(2 * (attempt + 1))  # 2초, 4초, 6초 쉬고 다시
        raise RuntimeError(f"{self.max_retries}번 재시도 후 실패: {url} ({err})")

    def get_notice(self, item: ListItem) -> Notice:
        return self.parse_detail(item, self.fetch(item.url)).finalize()
