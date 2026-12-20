# -*- coding: utf-8 -*-
"""저장 담당. 지금은 SQLite 파일(기본: data/notices.db)에 저장하고 읽는다.

DB 를 쓰고 읽는 곳은 이 파일 하나로 모은다.
- 쓰기(수집기): SQLiteStore 의 has, get_hash, upsert, stats, sample
- 읽기(검색·챗봇): load_documents() 가 공지 + 그림 글자(OCR) + 첨부파일 글자를 합쳐 돌려준다.
- 바뀜 확인(자동 갱신): data_version() 이 바뀌면 검색 색인을 다시 만든다.

배포할 때
- 파일 위치는 환경 변수 KAU_DB_PATH 로 바꿀 수 있다 (예: Railway 의 영구 저장소 /data/notices.db).
- 나중에 Postgres(Supabase 등)로 옮기면 같은 이름의 함수(load_documents, data_version)와
  같은 모양의 Store 를 하나 더 만들고 여기서 바꿔 끼우면 된다. search.py·chat.py 는 안 바뀐다.
"""
import json
from datetime import datetime
import os
import sqlite3
from collections import defaultdict

DEFAULT_PATH = os.environ.get("KAU_DB_PATH") or os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "data", "notices.db")

# 첨부파일 글자는 길고 양식(빈칸)이 많아서, 검색·답변에는 앞부분만 쓴다
ATTACH_PER_FILE = 3000
ATTACH_PER_NOTICE = 6000


def connect(path: str = None, timeout: float = 30):
    """DB 연결을 연다. ocr.py·attach.py 처럼 자기 표를 따로 쓰는 프로그램도 이걸 쓴다."""
    path = path or DEFAULT_PATH
    os.makedirs(os.path.dirname(path), exist_ok=True)
    db = sqlite3.connect(path, timeout=timeout)
    db.row_factory = sqlite3.Row
    return db


def _has_table(db, name):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone()


def load_documents(path: str = None):
    """검색·답변용 공지 목록. 공지마다 dict 하나:
    source, board, post_id, title, posted_at, department, body, url, pinned, ...
    + ocr(그림에서 읽은 글자), attach(첨부파일 글자 앞부분), images·attachments(목록)"""
    db = connect(path)
    try:
        ocr = {}
        if _has_table(db, "notice_ocr"):  # ocr.py 가 그림에서 읽은 글자
            for r in db.execute("SELECT source, board, post_id, text FROM notice_ocr"):
                ocr[(r["source"], r["board"], r["post_id"])] = r["text"] or ""
        att = defaultdict(list)
        if _has_table(db, "notice_attach"):  # attach.py 가 뽑은 첨부파일 글자 (hwp, pdf 등)
            for r in db.execute("SELECT source, board, post_id, name, text FROM notice_attach "
                                "WHERE status='ok' ORDER BY rowid"):
                att[(r["source"], r["board"], r["post_id"])].append(
                    f"[첨부: {r['name']}]\n{(r['text'] or '')[:ATTACH_PER_FILE]}")
        docs = []
        has_rm = _has_column(db, "notices", "removed_at")
        for r in db.execute("SELECT * FROM notices" + (" WHERE removed_at IS NULL" if has_rm else "")):  # 학교 사이트에서 지워진 글은 뺀다
            d = dict(r)
            key = (d["source"], d["board"], d["post_id"])
            d["body"] = d["body"] or ""
            d["title"] = d["title"] or ""
            d["ocr"] = ocr.get(key, "")
            d["attach"] = "\n".join(att.get(key, []))[:ATTACH_PER_NOTICE]
            d["images"] = json.loads(d["images"] or "[]")
            d["attachments"] = json.loads(d["attachments"] or "[]")
            docs.append(d)
        return docs
    finally:
        db.close()


def _has_column(db, table, col):
    return any(r[1] == col for r in db.execute(f"PRAGMA table_info({table})"))


def data_version(path: str = None) -> str:
    """내용이 바뀌었는지 알아보는 짧은 표시. 새 글·고친 글·새 OCR/첨부 글자가 들어오면 달라진다."""
    db = connect(path)
    try:
        parts = [str(db.execute("SELECT COUNT(*), MAX(collected_at), MAX(updated_at)" + (", COUNT(removed_at)" if _has_column(db, "notices", "removed_at") else "") + " FROM notices").fetchone()[:])]
        for t in ("notice_ocr", "notice_attach"):
            if _has_table(db, t):
                parts.append(str(db.execute(f"SELECT COUNT(*), MAX(rowid) FROM {t}").fetchone()[:]))
        return "|".join(parts)
    finally:
        db.close()

SCHEMA = """
CREATE TABLE IF NOT EXISTS notices (
    source       TEXT NOT NULL,   -- 사이트 이름
    board        TEXT NOT NULL,   -- 게시판 이름
    post_id      TEXT NOT NULL,   -- 글번호
    title        TEXT,
    posted_at    TEXT,            -- 게시일 YYYY-MM-DD
    department   TEXT,            -- 작성 부서
    body         TEXT,            -- 본문 텍스트
    attachments  TEXT,            -- 첨부 [{"name","url"}] (JSON 글자)
    images       TEXT,            -- 본문 속 그림 [{"alt","url"}] (JSON 글자)
    url          TEXT,            -- 원문 주소
    collected_at TEXT,            -- 수집 시각
    content_hash TEXT,            -- 제목+본문+첨부 이름의 지문
    pinned       INTEGER DEFAULT 0,
    updated_at   TEXT,            -- 내용이 바뀌어 다시 저장한 시각
    PRIMARY KEY (source, board, post_id)
);
"""


class SQLiteStore:
    def __init__(self, path: str = None):
        self.db = connect(path)
        self.db.executescript(SCHEMA)
        if not _has_column(self.db, "notices", "removed_at"):  # 학교 사이트에서 지워진 글 표시 칸 (예전 DB 에도 추가)
            self.db.execute("ALTER TABLE notices ADD COLUMN removed_at TEXT")
            self.db.commit()

    def has(self, source, board, post_id) -> bool:
        return self.get_hash(source, board, post_id) is not None

    def get_hash(self, source, board, post_id):
        row = self.db.execute(
            "SELECT content_hash FROM notices WHERE source=? AND board=? AND post_id=?",
            (source, board, post_id)).fetchone()
        return row[0] if row else None

    def upsert(self, n: dict) -> str:
        """새 글이면 'new', 내용이 바뀌었으면 'updated', 같으면 'same' 을 돌려준다."""
        old = self.get_hash(n["source"], n["board"], n["post_id"])
        if old == n["content_hash"]:
            # 고정 여부만 바뀌었을 수 있으니 그것만 맞춰 둔다
            self.db.execute("UPDATE notices SET removed_at=NULL, pinned=? WHERE source=? AND board=? AND post_id=?",
                            (int(n["pinned"]), n["source"], n["board"], n["post_id"]))
            self.db.commit()
            return "same"
        row = dict(n, attachments=json.dumps(n["attachments"], ensure_ascii=False),
                   images=json.dumps(n.get("images", []), ensure_ascii=False),
                   pinned=int(n["pinned"]),
                   updated_at=n["collected_at"] if old else None)
        cols = list(row.keys())
        self.db.execute(
            f"INSERT OR REPLACE INTO notices ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
            [row[c] for c in cols])
        self.db.commit()
        return "updated" if old else "new"

    def missing(self, source, board, listed_ids, since_date):
        """since_date 이후 게시일인데 방금 본 목록에 없는 글(고정 공지 제외) [(글번호, 제목, 주소)]."""
        rows = self.db.execute(
            "SELECT post_id, title, url FROM notices WHERE source=? AND board=? AND pinned=0 AND removed_at IS NULL AND posted_at>=?",
            (source, board, since_date)).fetchall()
        return [tuple(r) for r in rows if r[0] not in listed_ids]

    def mark_removed(self, source, board, post_ids):
        """'지워짐' 표시: DB 에서 지우지는 않고 검색에서만 뺀다. 글이 다시 나타나면 upsert 가 되살린다."""
        for pid in post_ids:
            self.db.execute("UPDATE notices SET removed_at=? WHERE source=? AND board=? AND post_id=?",
                            (datetime.now().isoformat(timespec="seconds"), source, board, pid))
        self.db.commit()

    def stats(self):
        q = """SELECT board, COUNT(*) AS n,
                      SUM(CASE WHEN TRIM(COALESCE(title,''))='' THEN 1 ELSE 0 END) AS no_title,
                      SUM(CASE WHEN TRIM(COALESCE(body,''))='' THEN 1 ELSE 0 END) AS no_body,
                      SUM(CASE WHEN TRIM(COALESCE(body,''))='' AND images!='[]' THEN 1 ELSE 0 END) AS img_only,
                      MIN(posted_at) AS first, MAX(posted_at) AS last
               FROM notices GROUP BY source, board ORDER BY board"""
        return [dict(r) for r in self.db.execute(q)]

    def sample(self, limit=3):
        """확인용 예시: 첨부 있는 일반공지 / 고정 학사공지 / 일반 학사공지 를 고루 고른다."""
        picks = [
            "board='일반공지' AND attachments!='[]'",
            "board='학사공지' AND pinned=1",
            "board='학사공지' AND pinned=0",
            "1=1",
        ]
        out, ids = [], set()
        for cond in picks:
            for r in self.db.execute(f"SELECT * FROM notices WHERE {cond} ORDER BY posted_at DESC LIMIT 5"):
                key = (r["board"], r["post_id"])
                if key not in ids:
                    ids.add(key)
                    out.append(dict(r))
                    break
            if len(out) >= limit:
                break
        return out
