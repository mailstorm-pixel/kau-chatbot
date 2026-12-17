# -*- coding: utf-8 -*-
"""첨부파일(hwp, hwpx, pdf, docx, pptx) 글자 뽑기. AI를 쓰지 않아 비용 0원.

쓰는 법
  .venv/bin/python attach.py plan                  # 대상 파일 수만 보기
  .venv/bin/python attach.py run                   # 최근 1년 첨부 받아서 글자 뽑기 (끊겨도 다시 돌리면 이어서)
  .venv/bin/python attach.py run --since 2024-01-01
  .venv/bin/python attach.py run --redo            # 실패한 파일까지 다시
  .venv/bin/python attach.py status                # 형식별 성공률
  .venv/bin/python attach.py fetch                 # 파일만 받아 두기 (학교 서버에 접속되는 컴퓨터에서)
  .venv/bin/python attach.py ocr --plan            # 그림 첨부·스캔 pdf: 대상과 예상 비용만 (0원)
  .venv/bin/python attach.py ocr                   # 그림 첨부·스캔 pdf 를 AI 로 읽기 (돈 듦, 쪽당 약 2원)

- 받은 파일은 data/attach_files/ 에 둔다 (GitHub 에 안 올라감). 학교 서버 부담을 줄이려고 파일마다 1.5초 쉰다.
- 뽑은 글자는 notice_attach 표에 파일마다 한 줄. 공지 본문(notices 표)은 건드리지 않는다.
- search.py 가 이 표를 읽어 검색·답변에 자동으로 넣는다.
- 엑셀(xlsx, xls)도 읽는다. 단, 실제 학번·주민번호·휴대폰 번호가 적힌 시트는 개인정보 명단으로 보고 뺀다.
- 압축(zip)은 안의 문서(hwp·pdf·엑셀 등)를 읽는다. 압축 속 그림은 읽지 않는다.
- 그림 첨부(png, jpg)와 글자 없는 pdf(스캔본)는 run 에서는 'skipped'/'no_text' 로 남고, ocr 명령이 AI 로 읽는다.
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
READ = {"hwp", "hwpx", "pdf", "docx", "pptx", "xlsx", "xls", "zip"}   # AI 없이 읽는 형식 (0원)
IMG = {"jpg", "jpeg", "png", "gif", "bmp"}   # 그림 첨부: attach.py ocr 로 AI 가 읽음 (돈 듦)
OCR_MAX_PAGES = 30         # 스캔 pdf 는 앞 30쪽까지만 AI 로 읽음
OCR_WIDTH = 2000           # 스캔 pdf 한 쪽을 이 폭(픽셀)의 그림으로 바꿔 읽음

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


def sniff(ext, data):
    """확장자와 실제 내용이 다른 파일(예: 이름은 .hwp 인데 속은 pdf)을 바로잡는다."""
    head = data[:8]
    if head.startswith(b"%PDF"):
        return "pdf"
    if head.startswith(b"PK"):
        if ext in ("hwpx", "docx", "pptx", "xlsx", "zip"):
            return ext
        names = zipfile.ZipFile(io.BytesIO(data)).namelist()
        if any(n.startswith("Contents/") for n in names):
            return "hwpx"
        if any(n.startswith("word/") for n in names):
            return "docx"
        if any(n.startswith("xl/") for n in names):
            return "xlsx"
        return "zip"
    if head.startswith(b"\xd0\xcf\x11\xe0") and ext not in ("hwp", "xls"):
        return "hwp"
    return ext


_PERSONAL = re.compile(r"^(?:20\d{8}|\d{6}-?[1-4]\d{6}|01[016789]-?\d{3,4}-?\d{4})$")  # 학번·주민번호·휴대폰


def _rows_text(rows):
    """표의 행들을 글자로. 실제 학번·주민번호·휴대폰 번호가 3칸 이상 적힌 표는 개인정보 명단으로 보고 통째로 뺀다.
    (빈 신청서 양식이나 교과목 목록처럼 머리글에만 '학번'이 있는 표는 읽는다)"""
    out, hits = [], 0
    for row in rows:
        cells = [str(c).strip() for c in row if c is not None and str(c).strip()]
        if not cells:
            continue
        hits += sum(1 for c in cells if _PERSONAL.match(c.replace(" ", "").removesuffix(".0")))
        if hits >= 3:
            return "", True
        out.append(" | ".join(cells))
    return "\n".join(out), False


def xlsx_text(data):
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    parts, private = [], 0
    for ws in wb.worksheets:
        t, p = _rows_text(ws.iter_rows(values_only=True))
        private += p
        if t:
            parts.append(f"[시트: {ws.title}]\n{t}")
    if private and not parts:
        raise ValueError("개인정보 명단(학번·휴대폰 번호 등)이라 읽지 않음")
    return "\n".join(parts)


def xls_text(data):
    import xlrd
    wb = xlrd.open_workbook(file_contents=data)
    parts, private = [], 0
    for sh in wb.sheets():
        t, p = _rows_text(sh.row_values(i) for i in range(sh.nrows))
        private += p
        if t:
            parts.append(f"[시트: {sh.name}]\n{t}")
    if private and not parts:
        raise ValueError("개인정보 명단(학번·휴대폰 번호 등)이라 읽지 않음")
    return "\n".join(parts)


def _zip_name(info):
    if info.flag_bits & 0x800:  # 이름이 UTF-8 로 적힌 경우
        return info.filename
    try:
        return info.filename.encode("cp437").decode("cp949")  # 한국 윈도우에서 만든 압축
    except Exception:
        return info.filename


def zip_text(data):
    """압축 안의 문서(hwp·pdf·엑셀 등)를 하나씩 읽어 이어 붙인다. 그림·압축 속 압축은 읽지 않는다."""
    z = zipfile.ZipFile(io.BytesIO(data))
    parts = []
    for info in z.infolist():
        name = _zip_name(info)
        ext = ext_of(name)
        if info.is_dir() or ext not in READ - {"zip"} or info.file_size > MAX_UNZIP:
            continue
        try:
            inner = z.read(info)
            t = tidy(extract(sniff(ext, inner), inner))
        except Exception:
            continue
        if t:
            parts.append(f"[압축 속 파일: {os.path.basename(name)}]\n{t}")
    return "\n".join(parts)


def extract(ext, data):
    if ext == "xlsx":
        return xlsx_text(data)
    if ext == "xls":
        return xls_text(data)
    if ext == "zip":
        return zip_text(data)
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

def local_path(url):
    return os.path.join(FILE_DIR, re.sub(r"[^0-9A-Za-z._-]", "_", url.split("/upfile/")[-1]))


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
                    path = local_path(t["url"])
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
                text = tidy(extract(sniff(t["ext"], data), data))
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


def _download(s, url):
    time.sleep(WAIT)
    r = s.get(url, timeout=60, stream=True)
    r.raise_for_status()
    data = r.raw.read(MAX_FILE + 1, decode_content=True)
    if len(data) > MAX_FILE:
        raise ValueError("30MB 넘는 파일")
    return data


def cmd_fetch(a):
    """아직 내려받지 않은 첨부(새로 읽게 된 엑셀·압축·그림 포함)만 받아 둔다. 글자 뽑기·AI 는 안 함 (0원).
    학교 서버에 접속할 수 있는 컴퓨터에서 미리 받아 둘 때 쓴다."""
    db = connect()
    os.makedirs(FILE_DIR, exist_ok=True)
    ok_urls = {r[0] for r in db.execute("SELECT url FROM notice_attach WHERE status='ok'")}
    urls = list(dict.fromkeys(t["url"] for t in targets(db, a.since, a.until)
                              if t["ext"] in READ | IMG and t["url"] not in ok_urls
                              and not os.path.exists(local_path(t["url"]))))
    s = requests.Session()
    s.headers["User-Agent"] = USER_AGENT
    got = err = 0
    for k, url in enumerate(urls, 1):
        try:
            data = _download(s, url)
            open(local_path(url), "wb").write(data)
            got += 1
        except Exception as e:
            err += 1
            print(f"[{k}/{len(urls)}] 실패: {url} ← {type(e).__name__}: {str(e)[:120]}", flush=True)
    print(f"첨부 받기: 대상 {len(urls)}개, 받음 {got}개, 실패 {err}개 → {FILE_DIR}")


def _ocr_pages(data, ext):
    """AI 로 읽을 그림 목록. 그림 첨부는 1장, 스캔 pdf 는 쪽마다 1장."""
    from PIL import Image
    if ext in IMG:
        return [Image.open(io.BytesIO(data))]
    import pypdfium2 as pdfium
    pdf = pdfium.PdfDocument(data)
    out = []
    for i in range(min(len(pdf), OCR_MAX_PAGES)):
        page = pdf[i]
        scale = min(4.0, OCR_WIDTH / page.get_width())
        out.append(page.render(scale=scale).to_pil())
    return out


def cmd_ocr(a):
    """그림 첨부(jpg·png 등)와 글자 없는 스캔 pdf 를 AI(Claude)로 읽는다. 돈이 든다 (그림·쪽당 약 2원, Haiku).
    읽은 결과는 ocr_images 표에 '파일 지문#쪽' 단위로 남겨, 끊겨도 이어서 하고 같은 파일을 두 번 읽지 않는다."""
    import hashlib
    import ocr as O
    db = connect()
    odb = O.connect()  # ocr_images 표를 만들어 둠 (같은 DB 파일)
    rows = [dict(r) for r in db.execute(
        "SELECT a.* FROM notice_attach a JOIN notices n USING (source, board, post_id) "
        "WHERE n.posted_at >= ? AND (n.posted_at <= ? OR ? IS NULL) AND a.status != 'ok' "
        "AND (a.ext IN (%s) OR (a.ext = 'pdf' AND a.status = 'no_text')) "
        "ORDER BY n.posted_at DESC" % ",".join("?" * len(IMG)),
        [a.since, a.until, a.until, *sorted(IMG)])]
    if a.limit:
        rows = rows[:a.limit]
    done = {r[0]: r for r in odb.execute("SELECT url, status, text FROM ocr_images")}
    client = None if a.plan else O._client()
    usd, n_pages, n_new = 0.0, 0, 0
    for k, t in enumerate(rows, 1):
        path = local_path(t["url"])
        if not os.path.exists(path):
            print(f"[{k}/{len(rows)}] 파일 없음(먼저 attach.py fetch): {t['name'][:40]}")
            continue
        data = open(path, "rb").read()
        ext = sniff(t["ext"], data)
        fp = hashlib.sha1(data).hexdigest()[:16]
        try:
            pages = _ocr_pages(data, ext)
        except Exception as e:
            print(f"[{k}/{len(rows)}] 그림으로 못 바꿈: {t['name'][:40]} ← {e}")
            continue
        n_pages += len(pages)
        texts, err = [], None
        for i, img in enumerate(pages, 1):
            key = f"file:{fp}#p{i}"
            prev = done.get(key)
            if prev and prev[1] == "ok":
                texts.append(prev[2] or "")
                continue
            n_new += 1
            if a.plan:
                continue
            try:
                r = O.read_image(client, a.model, img)
                O.save_image(odb, key, a.model, r)
                done[key] = (key, "ok", r["text"])
                usd += r["cost_usd"]
                texts.append(r["text"])
            except Exception as e:
                O.save_image(odb, key, a.model, error=e)
                err = f"{type(e).__name__}: {e}"[:300]
        if a.plan:
            continue
        parts = [(f"({i}쪽)\n" if len(pages) > 1 else "") + x.strip()
                 for i, x in enumerate(texts, 1) if x.strip() and x.strip() != "[글자 없음]"]
        text = tidy("\n".join(parts))
        status = "error" if err else ("ok" if len(text) >= 20 else "no_text")
        db.execute("UPDATE notice_attach SET status=?, chars=?, text=?, error=?, done_at=? "
                   "WHERE source=? AND board=? AND post_id=? AND url=?",
                   (status, len(text), text, err, datetime.now().isoformat(timespec="seconds"),
                    t["source"], t["board"], t["post_id"], t["url"]))
        db.commit()
        print(f"[{k}/{len(rows)}] {t['board']} {t['post_id']} {ext:4} {len(pages)}쪽 {status:7} {len(text):5}자 "
              f"누적 ${usd:.3f} {t['name'][:36]}", flush=True)
    avg = odb.execute("SELECT AVG(cost_usd) FROM ocr_images WHERE status='ok' AND model=?", (a.model,)).fetchone()[0] or 0.002
    if a.plan:
        print(f"대상 파일 {len(rows)}개, {n_pages}쪽(장) 중 새로 읽을 것 {n_new}개, 예상 약 ${n_new * avg:.3f} (약 {n_new * avg * 1450:,.0f}원)")
    else:
        print(f"이번 실행: 새로 읽은 쪽(장) {n_new}개, 비용 ${usd:.4f} (약 {usd * 1450:,.0f}원)")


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
    for name, fn in (("plan", cmd_plan), ("run", cmd_run), ("status", cmd_status),
                     ("fetch", cmd_fetch), ("ocr", cmd_ocr)):
        s = sub.add_parser(name)
        s.set_defaults(fn=fn)
        if name != "status":
            s.add_argument("--since", default=DEFAULT_SINCE)
            s.add_argument("--until", default=None)
        if name in ("run", "ocr"):
            s.add_argument("--limit", type=int, default=0)
        if name == "run":
            s.add_argument("--redo", action="store_true")
        if name == "ocr":
            s.add_argument("--plan", action="store_true", help="AI 를 부르지 않고 대상과 예상 비용만")
            s.add_argument("--model", default="claude-haiku-5-5")
    a = p.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
