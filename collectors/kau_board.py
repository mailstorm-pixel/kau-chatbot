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


BLOCK_TAGS = ["p", "div", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "table", "ul", "ol", "blockquote"]


def clean_text(node) -> str:
    """HTML 본문을 읽기 좋은 글자로 바꾼다.
    문단(p, div, 표의 줄 등) 끝에서만 줄을 바꾸고, 글자 꾸밈(span, b 등)은 이어 붙인다.
    표의 칸 사이에는 ' | ' 를 넣는다."""
    if node is None:
        return ""
    for br in node.find_all("br"):
        br.replace_with("\n")
    for td in node.find_all(["td", "th"]):
        td.append(" | ")
    for tag in node.find_all(BLOCK_TAGS):
        tag.append("\n")
    text = node.get_text("")
    lines = [re.sub(r"[ \t\u00a0\u200b\ufeff]+", " ", ln).strip(" |") .strip() for ln in text.split("\n")]
    out, blank = [], False
    for ln in lines:
        if ln:
            out.append(ln)
            blank = False
        elif not blank and out:
            out.append("")
            blank = True
    return "\n".join(out).strip()


def body_images(node, page_url):
    """본문 속 그림(포스터 등). 글 없이 그림만 있는 공지가 많아 주소와 설명(alt)을 남긴다."""
    if node is None:
        return []
    out = []
    for img in node.find_all("img", src=True):
        out.append({"alt": (img.get("alt") or "").strip(), "url": urljoin(page_url, img["src"])})
    return out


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
        conts = soup.select_one(".view_conts")
        images = body_images(conts, item.url)
        body = clean_text(conts)
        return Notice(
            source=self.source, board=self.board, post_id=item.post_id,
            title=title, posted_at=date, department=dept, body=body,
            attachments=files, images=images, url=item.url, pinned=item.pinned,
        )
