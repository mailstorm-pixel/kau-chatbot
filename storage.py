# -*- coding: utf-8 -*-
"""저장 담당. 지금은 내 컴퓨터의 SQLite 파일(data/notices.db)에 저장한다.

나중에 Supabase 로 옮길 때는 같은 함수 이름(has, get_hash, upsert, stats, sample)을 가진
SupabaseStore 를 하나 더 만들고 run.py 에서 바꿔 끼우면 된다. 수집기 코드는 안 바뀐다.
"""
import json
import os
import sqlite3

DEFAULT_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "notices.db")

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
    def __init__(self, path: str = DEFAULT_PATH):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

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
            self.db.execute("UPDATE notices SET pinned=? WHERE source=? AND board=? AND post_id=?",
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
