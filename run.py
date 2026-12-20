# -*- coding: utf-8 -*-
"""공지 수집 실행 파일.

  python run.py test            각 게시판 1~2페이지만 수집하고 결과 3개 보여 주기
  python run.py full            전체 수집 (이미 저장된 글은 건너뜀, 중간에 멈춰도 이어서 가능)
  python run.py update          새 글만 수집 (최신 1~3페이지 확인, 새 글 추가·바뀐 글 갱신)
  python run.py report          저장된 결과 보고 (게시판별 개수·빈 글·날짜 범위)

  --board notice / acdnoti      한 게시판만
  --pages N                     test/update 에서 확인할 페이지 수
"""
import argparse
import json
import sys

from collectors import all_collectors
from collectors.base import ListItem
from storage import SQLiteStore


def log(*a):
    print(*a, flush=True)


def collect(col, store, pages, recheck):
    """pages 범위의 목록을 돌며 글을 저장한다.
    recheck=False: 이미 저장된 글은 상세 페이지를 열지 않음 (전체 수집)
    recheck=True : 저장된 글도 다시 열어 해시를 비교 (새 글만 수집 모드)
    """
    listed = {}  # 이번에 목록에서 본 글 {글번호: (게시일, 고정 여부)} — 지워진 글 찾는 데 쓴다
    seen = set()  # 고정 공지가 페이지마다 반복되므로 글번호로 한 번만 처리
    count = {"new": 0, "updated": 0, "same": 0, "skipped": 0, "error": 0}
    for page in pages:
        try:
            items = col.list_page(page)
        except RuntimeError as e:
            log(f"  [목록 실패] {page}페이지: {e}")
            count["error"] += 1
            continue
        if not items:
            log(f"  {page}페이지가 비어 있어 멈춤")
            break
        for it in items:
            if it.post_id in seen:
                continue
            seen.add(it.post_id)
            listed[it.post_id] = (it.posted_at, it.pinned)
            if not recheck and store.has(col.source, col.board, it.post_id):
                count["skipped"] += 1
                continue
            try:
                n = col.get_notice(it)
            except Exception as e:  # 한 글이 실패해도 나머지는 계속
                log(f"  [상세 실패] {it.post_id} {it.title[:30]}: {e}")
                count["error"] += 1
                continue
            result = store.upsert(n.to_dict())
            count[result] += 1
            if result != "same":
                log(f"  [{result}] {n.posted_at} {n.title[:40]}")
        log(f"  - {col.board} {page}페이지 끝 {count}")
    count["listed"] = listed
    return count


def show_samples(store, k=3):
    for i, r in enumerate(store.sample(k), 1):
        files = json.loads(r["attachments"] or "[]")
        body = r["body"] or ""
        log(f"\n=== 예시 {i} ===")
        log(f"게시판: {r['board']} | 글번호: {r['post_id']} | 고정공지: {'예' if r['pinned'] else '아니오'}")
        log(f"제목: {r['title']}")
        log(f"게시일: {r['posted_at']} | 부서: {r['department']}")
        log(f"원문: {r['url']}")
        log(f"첨부({len(files)}): " + ", ".join(f["name"] for f in files))
        imgs = json.loads(r["images"] or "[]")
        if imgs:
            log(f"본문 그림({len(imgs)}): " + ", ".join(i["alt"] or i["url"] for i in imgs[:3]))
        log(f"수집 시각: {r['collected_at']} | 해시: {r['content_hash'][:12]}…")
        log(f"본문({len(body)}자): {body[:200].replace(chr(10), ' / ')}{'…' if len(body) > 200 else ''}")


def report(store):
    log("\n게시판 | 글 수 | 제목 빈 글 | 본문 빈 글(그 중 그림만 있는 글) | 게시일 범위")
    for s in store.stats():
        log(f"{s['board']} | {s['n']} | {s['no_title']} | {s['no_body']}({s['img_only']}) | {s['first']} ~ {s['last']}")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("mode", choices=["test", "full", "update", "report"])
    p.add_argument("--board", default=None)
    p.add_argument("--pages", type=int, default=None)
    p.add_argument("--db", default=None, help="저장 파일 경로 (기본 data/notices.db)")
    a = p.parse_args()

    store = SQLiteStore(a.db) if a.db else SQLiteStore()
    if a.mode == "report":
        report(store)
        return

    cols = all_collectors()
    if a.board:
        cols = {a.board: cols[a.board]}

    errors = 0
    for key, col in cols.items():
        if a.mode == "test":
            pages = range(1, (a.pages or 2) + 1)
        elif a.mode == "update":
            pages = range(1, (a.pages or 3) + 1)
        else:
            last = col.last_page() or 10000
            log(f"{col.board}: 전체 {last}페이지")
            pages = range(1, last + 1)
        log(f"\n[{col.board}] {a.mode} 시작")
        c = collect(col, store, pages, recheck=(a.mode == "update"))
        errors += c["error"]
        if a.mode == "update" and not c["error"] and c["listed"]:  # 목록을 빠짐없이 읽었을 때만 지워진 글을 찾는다
            dates = [d for d, pin in c["listed"].values() if d and not pin]
            if dates:
                cand = store.missing(col.source, col.board, set(c["listed"]), min(dates))
                gone = []
                for pid, title, url in cand[:30]:  # 목록에 없다고 바로 지우지 않고, 원문 주소를 직접 열어 정말 없는지 확인한다
                    try:
                        n = col.get_notice(ListItem(board=col.board, post_id=pid, url=url, title=title))
                        if (n.title or "").strip() or (n.body or "").strip():
                            continue  # 아직 있음 (목록 순서·쪽수 때문에 안 보였을 뿐)
                    except Exception as e:
                        if "404" not in str(e) and "찾을 수 없" not in str(e):
                            continue  # 네트워크 오류 등은 '지워짐'으로 보지 않는다
                    gone.append(pid)
                if gone:
                    store.mark_removed(col.source, col.board, gone)
                    log(f"  [지워진 글] 학교 사이트에서 사라진 글 {len(gone)}개를 검색에서 뺐어요: {gone}")
        log(f"[{col.board}] 끝: 새 글 {c['new']}, 고친 글 {c['updated']}, 그대로 {c['same']}, 실패 {c['error']}")

    if a.mode == "test":
        show_samples(store)
    report(store)
    if a.mode == "update" and errors:
        log(f"\n실패 {errors}건이 있어서 종료 코드 1 로 끝냅니다 (자동 실행이 '실패'로 표시하도록).")
        return 1


if __name__ == "__main__":
    sys.exit(main())
