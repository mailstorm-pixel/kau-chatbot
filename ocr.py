# -*- coding: utf-8 -*-
"""그림 공지의 그림 속 글자 읽기 (OCR, Claude 비전).

본문 글이 거의 없고(기본 100자 미만) 그림이 붙은 공지를 골라, 그림을 받아 Claude 에게 글자를 그대로 옮겨 적게 한다.
결과는 data/notices.db 의 두 표에 들어간다.
- ocr_images : 그림 한 장마다 읽은 글자 (이어받기의 단위. 이미 읽은 그림은 다시 읽지 않는다)
- notice_ocr : 공지 하나의 그림 글자를 순서대로 합친 것. search.py / chat.py 가 이 표를 읽어 검색·답변에 쓴다.

실행 예
  .venv/bin/python ocr.py plan                      # 대상 수와 예상 비용만 보기 (돈 안 듦)
  .venv/bin/python ocr.py run --limit 10            # 10개만 시험
  .venv/bin/python ocr.py run                       # 전체 (최근 1년). 끊겨도 다시 돌리면 이어서 한다
  .venv/bin/python ocr.py run --since 2020-01-01    # 더 오래된 글로 넓히기
  .venv/bin/python ocr.py run --post 11587 --redo      # 특정 글을 다시 읽기
  .venv/bin/python ocr.py run --model claude-sonnet-5-5 --redo   # 더 큰 모델로 전부 다시 읽기
  .venv/bin/python ocr.py report                    # 읽은 개수·실패·비용
  .venv/bin/python ocr.py show 11587                # 한 공지의 읽은 글자 보기
"""
import argparse
import base64
import hashlib
import io
import json
import os
import sqlite3
import sys
import time
from datetime import datetime

import requests
from PIL import Image

from chat import USD_KRW, _client
from collectors.base import USER_AGENT

ROOT = os.path.dirname(os.path.abspath(__file__))
from storage import DEFAULT_PATH as DB_PATH  # 위치는 storage.py 한 곳에서 정한다 (KAU_DB_PATH)
CACHE = os.path.join(ROOT, "data", "ocr_cache")   # 받아 둔 그림 (GitHub 에는 안 올림)

DEFAULT_MODEL = "claude-haiku-5-5"
# 1백만 토큰당 달러 (읽기, 쓰기). 생각(thinking) 토큰도 쓰기 값으로 매겨진다.
PRICES = {
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-opus-5-5": (4.00, 20.00),
}
DEFAULT_SINCE = "2025-12-12"
MAX_BODY = 300          # 본문이 이 글자 수보다 짧으면 대상 (100→300: 짧은 안내 + 내용은 그림인 글까지)
SCHOOL_WAIT = 1.0       # 학교 서버에서 그림 받을 때 1초 쉬기

# 그림 크기: AI 는 그림을 28픽셀 칸으로 나눠 보는데, 한 장에 약 4,700칸(긴 변 2,576픽셀)까지만 그대로 보고
# 그보다 크면 줄여 버린다. 공고문 글자는 보통 14픽셀 정도로 작아서, 폭을 약 2,000픽셀로 키운 뒤
# 위에서부터 한도 안의 조각(타일)으로 잘라 여러 장으로 보낸다. 작은 글자가 뭉개져 숫자를 틀리는 것을 막기 위해서다.
TARGET_W = 2000         # 조각의 폭 (원본이 작으면 최대 2배까지 키우고, 크면 줄인다)
MAX_UPSCALE = 2.0
MAX_PATCHES = 4600      # 조각 하나의 칸 수 상한 (AI 한도 4,784 보다 조금 작게)
OVERLAP = 120           # 조각끼리 겹치는 높이 (줄이 잘려 사라지지 않게)

PROMPT = """이 그림은 한국항공대학교 홈페이지 공지사항에 붙은 공고문/포스터입니다.
그림 속 글자를 빠짐없이, 적힌 그대로 옮겨 적어 주세요.

규칙
- 요약하거나 고치지 말고 원문 그대로 적습니다. 맞춤법이 틀려도 그대로 둡니다.
- 날짜·요일·시간·기간·금액·학점·전화번호·이메일·주소·인원 같은 숫자는 한 글자도 바꾸지 말고 적힌 모양 그대로 적습니다. (예: 2026. 12. 7.(월) ~ 12. 11.(금) 17:00)
- 위에서 아래, 왼쪽에서 오른쪽 읽는 순서로 적고, 줄은 원문처럼 나눕니다.
- 표는 한 행을 한 줄로 쓰고 칸 사이를 " | " 로 나눕니다. 첫 줄에 머리글 행을 적습니다. 합쳐진 칸은 해당 행마다 다시 적어 줍니다.
- 글머리표(○, -, ※, 1., 가.)는 그대로 둡니다.
- QR코드·로고·장식 그림은 [QR코드], [로고]처럼 짧게만 표시합니다.
- 흐리거나 작아서 확실히 읽을 수 없는 글자는 추측하지 말고 [판독불가]라고 적습니다.
- 글자가 전혀 없는 사진이면 [글자 없음] 한 줄만 적습니다.
- 설명이나 머리말 없이 옮겨 적은 글자만 출력합니다."""

TILE_NOTE = ("\n\n이 그림은 세로로 긴 한 장을 위에서부터 {n}조각으로 자른 것입니다(순서대로). "
             "조각끼리 위아래가 조금 겹치니, 겹친 줄은 한 번만 적어 한 장의 글로 이어서 적어 주세요.")

SCHEMA = """
CREATE TABLE IF NOT EXISTS ocr_images (
    url           TEXT PRIMARY KEY,
    status        TEXT,     -- ok / error
    text          TEXT,
    model         TEXT,
    width         INTEGER,
    height        INTEGER,
    tiles         INTEGER,
    input_tokens  INTEGER,
    output_tokens INTEGER,
    cost_usd      REAL,
    seconds       REAL,
    error         TEXT,
    done_at       TEXT
);
CREATE TABLE IF NOT EXISTS notice_ocr (
    source       TEXT NOT NULL,
    board        TEXT NOT NULL,
    post_id      TEXT NOT NULL,
    text         TEXT,             -- 그림 글자를 순서대로 합친 것 (검색·답변에 쓰임)
    images_total INTEGER,
    images_ok    INTEGER,
    model        TEXT,
    content_hash TEXT,             -- 읽을 때의 공지 지문. 공지가 바뀌면 다시 읽어야 함을 알 수 있다
    updated_at   TEXT,
    PRIMARY KEY (source, board, post_id)
);
"""


def connect():
    db = sqlite3.connect(DB_PATH)
    db.row_factory = sqlite3.Row
    db.executescript(SCHEMA)
    return db


def targets(db, since, until=None, board=None, max_body=MAX_BODY):
    """OCR 대상 공지: 기간 안, 본문이 짧고, 그림이 있는 글. 최신 글부터."""
    q = ("SELECT source, board, post_id, title, posted_at, images, content_hash FROM notices "
         "WHERE posted_at >= ? AND LENGTH(TRIM(COALESCE(body,''))) < ? AND images != '[]'")
    args = [since, max_body]
    if until:
        q += " AND posted_at <= ?"
        args.append(until)
    if board:
        q += " AND board = ?"
        args.append(board)
    q += " ORDER BY posted_at DESC, CAST(post_id AS INTEGER) DESC"
    out = []
    for r in db.execute(q, args):
        d = dict(r)
        d["images"] = json.loads(d["images"])
        out.append(d)
    return out


# ---------- 그림 받기와 자르기 ----------

def _cache_path(url):
    if url.startswith("data:"):  # 글 안에 바로 들어 있는 그림 (data:image/png;base64,...)
        ext = "." + url[5:url.find(";")].split("/")[-1]
    else:
        ext = os.path.splitext(url.split("?")[0])[1].lower() or ".img"
    return os.path.join(CACHE, hashlib.sha1(url.encode()).hexdigest()[:16] + ext)


_last_fetch = [0.0]


def download(url, session):
    """학교 서버에서 그림을 받는다(이미 받았으면 저장본 사용). 1초 간격, 최대 3번 재시도."""
    path = _cache_path(url)
    if os.path.exists(path) and os.path.getsize(path) > 0:
        return path
    os.makedirs(CACHE, exist_ok=True)
    if url.startswith("data:"):  # 학교 서버에 받으러 갈 필요 없이 글자를 풀면 그림이 된다
        with open(path, "wb") as f:
            data = url.split(",", 1)[1].replace(" ", "+")  # 글 안에서 '+' 가 빈칸으로 바뀐 경우가 있다
            f.write(base64.b64decode("".join(data.split())))
        return path
    err = None
    for attempt in range(3):
        wait = SCHOOL_WAIT - (time.time() - _last_fetch[0])
        if wait > 0:
            time.sleep(wait)
        _last_fetch[0] = time.time()
        try:
            r = session.get(url, timeout=30)
            if r.status_code == 404:
                raise FileNotFoundError(f"그림이 학교 서버에 없음(404): {url}")
            r.raise_for_status()
            with open(path, "wb") as f:
                f.write(r.content)
            return path
        except FileNotFoundError:
            raise
        except Exception as e:  # 네트워크 문제는 2·4초 쉬고 다시
            err = e
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"그림 받기 실패: {err}")


def _encode(img):
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    data = buf.getvalue()
    media = "image/png"
    if len(data) > 4_500_000:  # 한 장 5MB 한도 → 너무 크면 JPEG 로
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=92)
        data, media = buf.getvalue(), "image/jpeg"
    return {"type": "image", "source": {"type": "base64", "media_type": media,
                                         "data": base64.standard_b64encode(data).decode()}}


def _flatten(img):
    """투명한 바탕을 흰색으로 채운다. (그냥 바꾸면 투명 부분이 검게 되어 검은 글자가 사라진다)"""
    if hasattr(img, "seek"):
        img.seek(0)  # 움직이는 GIF 는 첫 장면
    if img.mode in ("RGBA", "LA") or "transparency" in img.info:
        img = img.convert("RGBA")
        bg = Image.new("RGB", img.size, (255, 255, 255))
        bg.paste(img, mask=img.split()[3])
        return bg
    return img.convert("RGB")


def tiles(path):
    """그림을 AI 에 보낼 조각들로 만든다. (조각 목록, 원래 폭, 원래 높이)
    path 자리에 이미 연 그림(PIL Image)을 줘도 된다 (첨부 PDF 쪽을 그림으로 바꾼 것 등)."""
    img = _flatten(path if isinstance(path, Image.Image) else Image.open(path))
    w, h = img.size
    scale = min(MAX_UPSCALE, TARGET_W / w)
    if abs(scale - 1) > 0.05:
        img = img.resize((round(w * scale), round(h * scale)), Image.LANCZOS)
    W, H = img.size
    tile_h = (MAX_PATCHES // -(-W // 28)) * 28  # 칸 수 한도에 맞는 조각 높이
    if H <= tile_h:
        return [_encode(img)], w, h
    n = -(-(H - OVERLAP) // (tile_h - OVERLAP))       # 필요한 조각 수
    th = -(-(H + (n - 1) * OVERLAP) // n)             # 조각 높이를 고르게
    out = []
    for k in range(n):
        top = k * (th - OVERLAP)
        out.append(_encode(img.crop((0, top, W, min(H, top + th)))))
    return out, w, h


# ---------- AI 로 읽기 ----------

def read_image(client, model, path):
    parts, w, h = tiles(path)
    prompt = PROMPT + (TILE_NOTE.format(n=len(parts)) if len(parts) > 1 else "")
    t0 = time.time()
    resp = client.messages.create(
        model=model,
        max_tokens=16000,
        messages=[{"role": "user", "content": parts + [{"type": "text", "text": prompt}]}],
    )
    if resp.stop_reason == "max_tokens":
        raise RuntimeError("글이 너무 길어 중간에 잘림(max_tokens)")
    if resp.stop_reason == "refusal":
        raise RuntimeError("AI 가 읽기를 거절함(refusal)")
    text = "".join(b.text for b in resp.content if b.type == "text").strip()
    pin, pout = PRICES.get(model, PRICES["claude-sonnet-5-5"])
    u = resp.usage
    cost = u.input_tokens / 1e6 * pin + u.output_tokens / 1e6 * pout
    return {"text": text, "width": w, "height": h, "tiles": len(parts),
            "input_tokens": u.input_tokens, "output_tokens": u.output_tokens,
            "cost_usd": cost, "seconds": round(time.time() - t0, 1)}


def save_image(db, url, model, r=None, error=None):
    now = datetime.now().isoformat(timespec="seconds")
    if r:
        db.execute("INSERT OR REPLACE INTO ocr_images VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                   (url, "ok", r["text"], model, r["width"], r["height"], r["tiles"],
                    r["input_tokens"], r["output_tokens"], r["cost_usd"], r["seconds"], None, now))
    else:
        db.execute("INSERT OR REPLACE INTO ocr_images (url, status, model, error, done_at) VALUES (?,?,?,?,?)",
                   (url, "error", model, str(error)[:300], now))
    db.commit()


def build_notice(db, n):
    """공지 하나의 그림 글자를 합쳐 notice_ocr 에 넣는다. 그림이 하나도 안 읽혔으면 넣지 않는다."""
    rows = {r["url"]: r for r in db.execute(
        f"SELECT * FROM ocr_images WHERE url IN ({','.join('?' * len(n['images']))})",
        [i["url"] for i in n["images"]])}
    parts, ok, models = [], 0, set()
    for k, img in enumerate(n["images"], 1):
        r = rows.get(img["url"])
        if not r or r["status"] != "ok":
            continue
        ok += 1
        models.add(r["model"])
        t = (r["text"] or "").strip()
        if not t or t == "[글자 없음]":
            continue
        head = f"(그림 {k}/{len(n['images'])})\n" if len(n["images"]) > 1 else ""
        parts.append(head + t)
    if ok == 0:
        return
    db.execute("INSERT OR REPLACE INTO notice_ocr VALUES (?,?,?,?,?,?,?,?,?)",
               (n["source"], n["board"], n["post_id"], "\n\n".join(parts), len(n["images"]), ok,
                ",".join(sorted(models)), n["content_hash"], datetime.now().isoformat(timespec="seconds")))
    db.commit()


# ---------- 명령 ----------

def estimate(db, ns, model):
    """대상 그림 수와 예상 비용. 이미 읽은 그림의 실제 비용이 있으면 그 평균으로, 없으면 어림값으로."""
    urls = {i["url"] for n in ns for i in n["images"]}
    done = {r[0] for r in db.execute("SELECT url FROM ocr_images WHERE status='ok'")}
    todo = len(urls - done)
    avg = db.execute("SELECT AVG(cost_usd) FROM ocr_images WHERE status='ok' AND model=?", (model,)).fetchone()[0]
    if avg is None:  # 어림: 조각당 읽기 약 1,800 토큰, 그림당 쓰기 약 2,500 토큰(생각 포함)
        pin, pout = PRICES.get(model, PRICES["claude-sonnet-5-5"])
        avg = (2 * 1800) / 1e6 * pin + 2500 / 1e6 * pout
    return len(urls), todo, todo * avg


def cmd_plan(a):
    db = connect()
    ns = targets(db, a.since, a.until, a.board, a.max_body)
    by = {}
    for n in ns:
        by[n["board"]] = by.get(n["board"], 0) + 1
    total, todo, usd = estimate(db, ns, a.model)
    print(f"대상 공지 {len(ns)}개 ({', '.join(f'{k} {v}' for k, v in by.items())}), {a.since} 이후")
    print(f"그림 {total}장 중 아직 안 읽은 그림 {todo}장")
    print(f"예상 비용({a.model}): 약 ${usd:.3f} (약 {usd * USD_KRW:,.0f}원)")


def cmd_run(a):
    db = connect()
    ns = targets(db, a.since, a.until, a.board, a.max_body)
    if a.post:
        ns = [n for n in ns if n["post_id"] in a.post]
    if a.limit:
        ns = ns[:a.limit]
    client = _client()
    session = requests.Session()
    session.headers["User-Agent"] = USER_AGENT
    done = {r["url"]: r for r in db.execute("SELECT url, status, model FROM ocr_images")}
    n_ok = n_err = n_skip = 0
    usd = 0.0
    for i, n in enumerate(ns, 1):
        for img in n["images"]:
            url = img["url"]
            prev = done.get(url)
            if prev and prev["status"] == "ok" and not a.redo:
                n_skip += 1
                continue
            try:
                path = download(url, session)
                r = read_image(client, a.model, path)
                save_image(db, url, a.model, r)
                usd += r["cost_usd"]
                n_ok += 1
                print(f"[{i}/{len(ns)}] {n['board']} {n['post_id']} 그림 읽음 "
                      f"({r['tiles']}조각, {len(r['text'])}자, ${r['cost_usd']:.4f}, {r['seconds']}초)", flush=True)
            except Exception as e:
                save_image(db, url, a.model, error=e)
                n_err += 1
                print(f"[{i}/{len(ns)}] {n['board']} {n['post_id']} 실패: {str(e)[:200]}", flush=True)
        build_notice(db, n)
    print(f"\n이번 실행: 새로 읽음 {n_ok}장, 실패 {n_err}장, 이미 읽어서 건너뜀 {n_skip}장")
    print(f"이번 실행 비용: ${usd:.4f} (약 {usd * USD_KRW:,.0f}원)")


def cmd_fetch(a):
    """그림만 받아 data/ocr_cache 에 둔다 (AI 안 부름, 0원). 학교 서버에 접속할 수 있는 컴퓨터에서 미리 받아 둘 때."""
    db = connect()
    ns = targets(db, a.since, a.until, a.board, a.max_body)
    done = {r[0] for r in db.execute("SELECT url FROM ocr_images WHERE status='ok'")}
    session = requests.Session()
    session.headers["User-Agent"] = USER_AGENT
    urls = list(dict.fromkeys(i["url"] for n in ns for i in n["images"] if i["url"] not in done))
    if a.limit:
        urls = urls[:a.limit]
    got = err = 0
    for k, url in enumerate(urls, 1):
        try:
            download(url, session)
            got += 1
        except Exception as e:
            err += 1
            print(f"[{k}/{len(urls)}] 실패: {str(e)[:150]}", flush=True)
    print(f"그림 받기: 대상 {len(urls)}장, 받음(또는 이미 있음) {got}장, 실패 {err}장 → {CACHE}")


def cmd_report(a):
    db = connect()
    ns = targets(db, a.since, a.until, a.board, a.max_body)
    urls = [i["url"] for n in ns for i in n["images"]]
    rows = {r["url"]: r for r in db.execute("SELECT * FROM ocr_images")}
    ok = [rows[u] for u in urls if u in rows and rows[u]["status"] == "ok"]
    err = [rows[u] for u in urls if u in rows and rows[u]["status"] == "error"]
    keys = {(n["source"], n["board"], n["post_id"]) for n in ns}
    got = [r for r in db.execute("SELECT * FROM notice_ocr") if (r["source"], r["board"], r["post_id"]) in keys]
    full = [r for r in got if r["images_ok"] == r["images_total"]]
    usd = sum(r["cost_usd"] or 0 for r in ok)
    print(f"{a.since} 이후 대상 공지 {len(ns)}개, 그림 {len(urls)}장")
    print(f"그림: 읽음 {len(ok)}장, 실패 {len(err)}장, 아직 안 함 {len(urls) - len(ok) - len(err)}장")
    print(f"공지: 글자 저장 {len(got)}개 (그림을 전부 읽은 공지 {len(full)}개)")
    long80 = sum(1 for r in got if len((r["text"] or "").strip()) >= 80)
    print(f"  그중 글자 80자 이상(챗봇이 '글 공지'로 다루는 공지) {long80}개")
    print(f"비용(읽은 그림 합계): ${usd:.4f} (약 {usd * USD_KRW:,.0f}원)")
    for r in err:
        print(f"  실패: {r['url'][:80]} → {(r['error'] or '')[:200]}")


def cmd_show(a):
    db = connect()
    for pid in a.post_ids:
        r = db.execute("SELECT n.title, n.posted_at, o.text FROM notices n JOIN notice_ocr o "
                       "USING (source, board, post_id) WHERE post_id=?", (pid,)).fetchone()
        if not r:
            print(f"{pid}: 읽은 글자 없음")
            continue
        print(f"===== {pid} {r['posted_at']} {r['title']}\n{r['text']}\n")


def main():
    p = argparse.ArgumentParser(description="그림 공지 글자 읽기(OCR)")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("plan", "run", "report", "fetch"):
        s = sub.add_parser(name)
        s.add_argument("--since", default=DEFAULT_SINCE, help="이 날짜 이후 게시글 (YYYY-MM-DD)")
        s.add_argument("--until", default=None, help="이 날짜까지 (오래된 글을 구간별로 할 때)")
        s.add_argument("--board", default=None, help="일반공지 / 학사공지")
        s.add_argument("--model", default=DEFAULT_MODEL)
        s.add_argument("--max-body", type=int, default=MAX_BODY,
                       help=f"본문이 이 글자 수보다 짧은 글만 (기본 {MAX_BODY}). 아주 큰 수(예: 999999)면 본문이 긴 글의 그림까지")
        if name in ("run", "fetch"):
            s.add_argument("--limit", type=int, default=0, help="앞에서부터 이 개수의 공지(fetch 는 그림)만")
        if name == "run":
            s.add_argument("--post", nargs="*", default=None, help="이 글번호들만")
            s.add_argument("--redo", action="store_true", help="이미 읽은 그림도 다시 읽기")
    s = sub.add_parser("show")
    s.add_argument("post_ids", nargs="+")
    a = p.parse_args()
    {"plan": cmd_plan, "run": cmd_run, "report": cmd_report, "show": cmd_show, "fetch": cmd_fetch}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
