# -*- coding: utf-8 -*-
"""첨부파일(hwp, hwpx, pdf, docx, pptx) 글자 뽑기. AI를 쓰지 않아 비용 0원.

쓰는 법
  .venv/bin/python attach.py plan                  # 대상 파일 수만 보기
  .venv/bin/python attach.py run                   # 최근 1년 첨부 받아서 글자 뽑기 (끊겨도 다시 돌리면 이어서)
  .venv/bin/python attach.py run --since 2024-01-01
  .venv/bin/python attach.py run --redo            # 실패한 파일까지 다시
  .venv/bin/python attach.py status                # 형식별 성공률

- 받은 파일은 data/attach_files/ 에 둔다 (GitHub 에 안 올라감). 학교 서버 부담을 줄이려고 파일마다 1.5초 쉰다.
- 뽑은 글자는 notice_attach 표에 파일마다 한 줄. 공지 본문(notices 표)은 건드리지 않는다.
- search.py 가 이 표를 읽어 검색·답변에 자동으로 넣는다.
- 엑셀(xlsx, xls)은 대부분 명단·양식이라 일부러 뺐다. 그림(png, jpg)과 압축(zip)도 뺐다.
- 글자가 없는 pdf(스캔본)는 'no_text' 로 남긴다 (필요하면 나중에 OCR).
"""
import argparse
import io
import json
import os
import re
import sqlite3
import struct
import time
import zipfile
import zlib
from collections import Counter
from datetime import datetime

import requests

ROOT = os.path.dirname(os.path.abspath(__file__))
from storage import DEFAULT_PATH as DB_PATH  # 위치는 storage.py 한 곳에서 정한다 (KAU_DB_PATH)
FILE_DIR = os.path.join(ROOT, "data", "attach_files")
USER_AGENT = "KAU-chatbot-notice-collector/0.1 (student contest project; 1 req/sec)"
DEFAULT_SINCE = "2025-12-12"
WAIT = 1.5                 # 파일 받기 사이 쉬는 시간(초)
MAX_FILE = 30 * 1024 * 1024    # 30MB 넘는 파일은 받지 않음
MAX_UNZIP = 20 * 1024 * 1024   # hwpx/docx 안의 한 부분이 이보다 크면 읽지 않음 (압축 폭탄 방지)
MAX_TEXT = 20000           # 파일 하나에서 저장할 최대 글자 수
READ = {"hwp", "hwpx", "pdf", "docx", "pptx"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS notice_attach (
    source   TEXT NOT NULL,
    board    TEXT NOT NULL,
    post_id  TEXT NOT NULL,
    url      TEXT NOT NULL,
    name     TEXT,
    ext      TEXT,
    status   TEXT,      -- ok / no_text(글자 없음, 스캔 pdf 등) / error / skipped(읽지 않는 형식)
    chars    INTEGER,
    text     TEXT,
    error    TEXT,
    done_at  TEXT,
    PRIMARY KEY (source, board, post_id, url)
);
"""


def connect():
    db = sqlite3.connect(DB_PATH, timeout=60)
    db.row_factory = sqlite3.Row
    db.executescript(SCHEMA)
    return db


def ext_of(name):
    m = re.search(r"\.([A-Za-z0-9]+)\s*$", name or "")
    return m.group(1).lower() if m else ""


# ---------- 형식별 글자 뽑기 ----------

def hwp_text(data):
    """한글(HWP 5) 파일: 문단 글자 기록(PARA_TEXT)만 골라 읽는다."""
    import olefile
    ole = olefile.OleFileIO(io.BytesIO(data))
    head = ole.openstream("FileHeader").read()
    flags = struct.unpack("<I", head[36:40])[0]
    if flags & 0x2:
        raise ValueError("암호 걸린 hwp")
    if flags & 0x4:
        raise ValueError("배포용 hwp(내용 잠김)")
    compressed = bool(flags & 0x1)
    secs = sorted((s for s in ole.listdir() if s[0] == "BodyText"),
                  key=lambda s: int(re.sub(r"\D", "", s[1]) or 0))
    out = []
    for s in secs:
        raw = ole.openstream(s).read()
        if compressed:
            raw = zlib.decompress(raw, -15)
        i = 0
        while i + 4 <= len(raw):
            h = struct.unpack("<I", raw[i:i + 4])[0]
            tag, size = h & 0x3FF, (h >> 20) & 0xFFF
            i += 4
            if size == 0xFFF:
                size = struct.unpack("<I", raw[i:i + 4])[0]
                i += 4
            if tag == 67:  # HWPTAG_PARA_TEXT
                out.append(_hwp_para(raw[i:i + size]))
            i += size
    text = "\n".join(t for t in out if t.strip())
    if not text.strip() and ole.exists("PrvText"):  # 미리보기 글자(앞부분만)라도
        text = ole.openstream("PrvText").read().decode("utf-16-le", "ignore")
    return text


def _hwp_para(b):
    chars, j, n = [], 0, len(b) // 2
    while j < n:
        c = struct.unpack("<H", b[j * 2:j * 2 + 2])[0]
        if c < 32:
            if c in (10, 13):
                chars.append("\n")
            elif c == 9:
                chars.append(" ")
            if c in (0, 10, 13) or 24 <= c <= 31:
                j += 1
            else:          # 표·그림 같은 조종 문자: 8칸을 차지
                j += 8
            continue
        chars.append(chr(c))
        j += 1
    return "".join(chars)


def _hwpx(data):
    z = zipfile.ZipFile(io.BytesIO(data))
    names = sorted((n for n in z.namelist() if re.match(r"Contents/section\d+\.xml$", n)),
                   key=lambda n: int(re.findall(r"\d+", n)[0]))
    out = []
    for n in names:
        if z.getinfo(n).file_size > MAX_UNZIP:
            continue
        xml = z.read(n).decode("utf-8", "ignore")
        for para in re.split(r"</hp:p>", xml):
            t = "".join(re.findall(r"<hp:t(?:\s[^>]*)?>([^<]*)</hp:t>", para))
            if t.strip():
                out.append(t)
    return _unescape("\n".join(out))


def _office(data, pattern, para_tag, text_tag):
    z = zipfile.ZipFile(io.BytesIO(data))
    names = sorted((n for n in z.namelist() if re.match(pattern, n)),
                   key=lambda n: [int(x) for x in re.findall(r"\d+", n)] or [0])
    out = []
    for n in names:
        if z.getinfo(n).file_size > MAX_UNZIP:
            continue
        xml = z.read(n).decode("utf-8", "ignore")
        for para in xml.split(para_tag):
            t = "".join(re.findall(rf"<{text_tag}(?:\s[^>]*)?>([^<]*)</{text_tag}>", para))
            if t.strip():
                out.append(t)
    return _unescape("\n".join(out))


def _unescape(text):
    for a, b in (("&lt;", "<"), ("&gt;", ">"), ("&quot;", '"'), ("&apos;", "'"), ("&amp;", "&")):
        text = text.replace(a, b)
    return text


def pdf_text(data):
    from pypdf import PdfReader
    r = PdfReader(io.BytesIO(data))
    if r.is_encrypted:
        try:
            r.decrypt("")
        except Exception:
            raise ValueError("암호 걸린 pdf")
    return "\n".join((p.extract_text() or "") for p in r.pages[:60])


def extract(ext, data):
    if ext == "hwp":
        return hwp_text(data)
    if ext == "hwpx":
        return _hwpx(data)
    if ext == "pdf":
        return pdf_text(data)
    if ext == "docx":
        return _office(data, r"word/document\.xml$", "</w:p>", "w:t")
    if ext == "pptx":
        return _office(data, r"ppt/slides/slide\d+\.xml$", "</a:p>", "a:t")
    raise ValueError("읽지 않는 형식")


def tidy(text):
    # hwp 에서 한 글자씩 읽은 '짝 글자(서로게이트)'를 제대로 합치고, 깨진 것은 버린다
    text = (text or "").encode("utf-16-le", "surrogatepass").decode("utf-16-le", "ignore")
    text = re.sub(r"[\ue000-\uf8ff]", "", text)  # 한글 프로그램 전용 기호(사용자 영역 글자)
    text = re.sub(r"[ \t 　]+", " ", text or "")
    text = re.sub(r"\n\s*\n+", "\n", text)
    return text.strip()[:MAX_TEXT]


# ---------- 대상 고르기·실행 ----------

def targets(db, since, until=None):
    q = "SELECT source, board, post_id, attachments FROM notices WHERE posted_at >= ? AND attachments != '[]'"
    args = [since]
    if until:
        q += " AND posted_at <= ?"
        args.append(until)
    q += " ORDER BY posted_at DESC, CAST(post_id AS INTEGER) DESC"
    out = []
    for r in db.execute(q, args):
        for a in json.loads(r["attachments"] or "[]"):
            if a.get("url"):
                out.append({"source": r["source"], "board": r["board"], "post_id": r["post_id"],
                            "name": a.get("name", ""), "url": a["url"], "ext": ext_of(a.get("name") or a["url"])})
    return out


def cmd_plan(a):
    db = connect()
    ts = targets(db, a.since, a.until)
    c = Counter(t["ext"] for t in ts)
    done = {r[0] for r in db.execute("SELECT url FROM notice_attach WHERE status != 'error'")}
    todo = [t for t in ts if t["ext"] in READ and t["url"] not in done]
    print(f"{a.since} 이후 첨부 {len(ts)}개: " + ", ".join(f"{k or '?'} {v}" for k, v in c.most_common()))
    print(f"읽을 형식({', '.join(sorted(READ))}) 중 아직 안 한 것 {len(todo)}개, 예상 시간 약 {len(todo) * (WAIT + 0.5) / 60:.0f}분, 비용 0원")


def cmd_run(a):
    db = connect()
    os.makedirs(FILE_DIR, exist_ok=True)
    ts = targets(db, a.since, a.until)
    # 이미 한 파일은 건너뛴다. --redo 면 실패(error)한 파일만 다시 한다
    skip_status = ("ok", "no_text", "skipped") if a.redo else ("ok", "no_text", "skipped", "error")
    seen = {(r[0], r[1], r[2], r[3]) for r in db.execute(
        f"SELECT source, board, post_id, url FROM notice_attach WHERE status IN ({','.join('?' * len(skip_status))})",
        skip_status)}
    todo = [t for t in ts if (t["source"], t["board"], t["post_id"], t["url"]) not in seen]
    if a.limit:
        todo = todo[:a.limit]
    s = requests.Session()
    s.headers["User-Agent"] = USER_AGENT
    cache = {}  # 같은 파일이 여러 공지에 붙은 경우 한 번만 받기
    for k, t in enumerate(todo, 1):
        status, text, err = "skipped", "", None
        if t["ext"] in READ:
            try:
                data = cache.get(t["url"])
                if data is None:
                    path = os.path.join(FILE_DIR, re.sub(r"[^0-9A-Za-z._-]", "_", t["url"].split("/upfile/")[-1]))
                    if os.path.exists(path):
                        data = open(path, "rb").read()
                    else:
                        time.sleep(WAIT)
                        r = s.get(t["url"], timeout=60, stream=True)
                        r.raise_for_status()
                        data = r.raw.read(MAX_FILE + 1, decode_content=True)
                        if len(data) > MAX_FILE:
                            raise ValueError("30MB 넘는 파일")
                        open(path, "wb").write(data)
                    cache[t["url"]] = data
                text = tidy(extract(t["ext"], data))
                status = "ok" if len(text) >= 20 else "no_text"
            except Exception as e:
                status, err = "error", f"{type(e).__name__}: {e}"[:300]
        db.execute("INSERT OR REPLACE INTO notice_attach VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                   (t["source"], t["board"], t["post_id"], t["url"], t["name"], t["ext"], status,
                    len(text), text, err, datetime.now().isoformat(timespec="seconds")))
        db.commit()
        print(f"[{k}/{len(todo)}] {t['board']} {t['post_id']} {t['ext']:5} {status:8} {len(text):6}자 {t['name'][:40]}"
              + (f" ← {err[:80]}" if err else ""), flush=True)
    cmd_status(a)


def cmd_status(a):
    db = connect()
    rows = db.execute("SELECT ext, status, COUNT(*), SUM(chars) FROM notice_attach GROUP BY ext, status").fetchall()
    by = {}
    for ext, st, n, ch in rows:
        by.setdefault(ext, Counter())[st] += n
    print("\n형식별 결과 (ok=글자 뽑음, no_text=글자 없음, error=실패, skipped=읽지 않는 형식)")
    for ext, c in sorted(by.items(), key=lambda x: -sum(x[1].values())):
        tot = sum(c.values())
        tried = tot - c["skipped"]
        rate = f"{c['ok'] / tried * 100:.0f}%" if tried else "-"
        print(f"  {ext or '?':5} {tot:4}개  ok {c['ok']:4}  no_text {c['no_text']:3}  error {c['error']:3}  skipped {c['skipped']:3}  성공률 {rate}")
    for r in db.execute("SELECT ext, name, error FROM notice_attach WHERE status='error' LIMIT 15"):
        print(f"  실패: {r[0]} {r[1][:40]} ← {r[2][:100]}")


def main():
    p = argparse.ArgumentParser(description="첨부파일 글자 뽑기 (AI 안 씀)")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name, fn in (("plan", cmd_plan), ("run", cmd_run), ("status", cmd_status)):
        s = sub.add_parser(name)
        s.set_defaults(fn=fn)
        if name != "status":
            s.add_argument("--since", default=DEFAULT_SINCE)
            s.add_argument("--until", default=None)
        if name == "run":
            s.add_argument("--limit", type=int, default=0)
            s.add_argument("--redo", action="store_true")
    a = p.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
