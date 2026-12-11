# -*- coding: utf-8 -*-
"""한국항공대 홈페이지(kau.ac.kr/kaulife) 게시판 수집기.

일반공지와 학사공지는 같은 게시판 프로그램을 써서 HTML 모양이 같다.
그래서 주소(path)와 code 만 다르게 해서 같은 코드를 두 번 쓴다.
"""
import re
import warnings
from typing import List, Optional
from urllib.parse import urljoin, urlparse, parse_qs

from bs4 import BeautifulSoup

from .base import BaseCollector, ListItem, Notice

warnings.filterwarnings("ignore")  # 맥 기본 파이썬의 SSL 경고 숨김

BASE = "https://kau.ac.kr/kaulife/"


def clean_text(node) -> str:
    """HTML 본문을 읽기 좋은 글자로 바꾼다 (줄바꿈 유지, 빈 줄 정리)."""
    if node is None:
        return ""
    for br in node.find_all("br"):
        br.replace_with("\n")
    text = node.get_text("\n")
    lines = [re.sub(r"[ \t ​]+", " ", ln).strip() for ln in text.split("\n")]
    out, blank = [], False
    for ln in lines:
        if ln:
            out.append(ln)
            blank = False
        elif not blank and out:
            out.append("")
            blank = True
    return "\n".join(out).strip()


class KauBoardCollector(BaseCollector):
    source = "kau.ac.kr"

    def __init__(self, board: str, path: str, code: str):
        super().__init__()
        self.board = board
        self.path = path   # 예: notice.php
        self.code = code   # 예: s1101
        self._last_page: Optional[int] = None

    def list_url(self, page: int) -> str:
        return f"{BASE}{self.path}?code={self.code}&page={page}"

    def post_url(self, seq: str) -> str:
        return f"{BASE}{self.path}?code={self.code}&mode=read&seq={seq}"

    def list_page(self, page: int) -> List[ListItem]:
        soup = BeautifulSoup(self.fetch(self.list_url(page)), "html.parser")
        last = soup.select_one(".pagination a.page_last")
        if last and last.get("href"):
            q = parse_qs(urlparse(last["href"]).query)
            if q.get("page"):
                self._last_page = int(q["page"][0])
        items = []
        for tr in soup.select("table.table_board tbody tr"):
            tds = tr.find_all("td")
            a = tr.select_one("td.tit a")
            if len(tds) < 4 or a is None:
                continue
            # BeautifulSoup 이 &amp; 를 & 로 자동으로 풀어 준다
            seq = parse_qs(urlparse(urljoin(BASE, a["href"])).query).get("seq", [""])[0]
            if not seq:
                continue
            title = a.find(string=True, recursive=False) or ""
            items.append(ListItem(
                board=self.board,
                post_id=seq,
                url=self.post_url(seq),
                title=title.strip(),
                posted_at=tds[3].get_text(strip=True),
                pinned="emp" in (tr.get("class") or []),
            ))
        return items

    def last_page(self) -> Optional[int]:
        if self._last_page is None:
            self.list_page(1)
        return self._last_page

    def parse_detail(self, item: ListItem, html: str) -> Notice:
        soup = BeautifulSoup(html, "html.parser")
        head = soup.select_one(".view_header")
        title, date, dept, files = item.title, item.posted_at, "", []
        if head:
            h = head.find("h4")
            if h:
                title = h.get_text(" ", strip=True)
            d = head.select_one("li.date")
            if d:
                date = d.get_text(" ", strip=True).replace("작성일", "").strip()
            w = head.select_one("li.writer")
            if w:
                dept = w.get_text(" ", strip=True).replace("작성자", "").strip()
            for a in head.select("li.attatch a[href]"):  # 사이트 철자가 attatch
                name = a.get("download") or a.get_text(strip=True)
                files.append({"name": name, "url": urljoin(item.url, a["href"])})
        body = clean_text(soup.select_one(".view_conts"))
        return Notice(
            source=self.source, board=self.board, post_id=item.post_id,
            title=title, posted_at=date, department=dept, body=body,
            attachments=files, url=item.url, pinned=item.pinned,
        )
