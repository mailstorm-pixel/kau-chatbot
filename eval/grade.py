# -*- coding: utf-8 -*-
"""챗봇 시험 채점기. 시험 문제는 eval/questions.json.

쓰는 법 (kau-chatbot 폴더에서)
  .venv/bin/python eval/grade.py search          # 무료. AI 안 부르고 '검색이 정답 공지를 찾는지'만 본다
  .venv/bin/python eval/grade.py chat            # 비용 어림만 보여 주고 멈춘다 (AI 안 부름)
  .venv/bin/python eval/grade.py chat --yes      # 실제로 AI에게 물어보고 채점 (질문당 약 2원)
  .venv/bin/python eval/grade.py grade 파일.jsonl  # 예전에 저장한 답을 다시 채점 (무료)
  --only Q01,Q05 를 붙이면 그 문제만 한다.

채점 기준
  링크: 답에 붙은 원문 링크(sources) 안에 정답 글번호가 있으면 O, 그림 카드에만 있으면 △, 없으면 X
  사실: questions.json 의 facts 가 답 글에 들어 있는지 (날짜는 '5월 10일', '5.10', '05/10' 모두 인정, 띄어쓰기 무시)
  status 가 ocr_pending 인 문제(답이 아직 안 읽힌 그림 속에 있음)는 건너뛴다.
"""
import argparse
import json
import os
import re
import sys
from datetime import date, datetime

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
OUT_DIR = os.path.join(HERE, "results")
WON_PER_Q = 2.0  # 실측 약 1.8원/질문 → 넉넉히 2원으로 어림
BOARD_CODE = {"s1201": "학사공지", "s1101": "일반공지"}


def load_questions(only=None):
    data = json.load(open(os.path.join(HERE, "questions.json"), encoding="utf-8"))
    qs = data["questions"]
    if only:
        want = {x.strip().upper() for x in only.split(",")}
        qs = [q for q in qs if q["id"].upper() in want]
    return date.fromisoformat(data["today"]), qs


def post_key(url):
    """원문 주소에서 (게시판, 글번호)를 뽑는다."""
    code = re.search(r"code=(s\d+)", url or "")
    seq = re.search(r"seq=(\d+)", url or "")
    return (BOARD_CODE.get(code.group(1), "") if code else "", seq.group(1) if seq else "")


def norm(text):
    return re.sub(r"\s+", "", (text or "")).lower()


def date_found(text, iso):
    y, m, d = (int(x) for x in iso.split("-"))
    pats = [rf"(?<!\d)0?{m}\s*월\s*0?{d}\s*일",
            rf"(?<!\d)0?{m}\s*[./]\s*0?{d}(?!\d)",
            rf"{y}-0?{m}-0?{d}(?!\d)",
            rf"(?<![\d-])0?{m}-0?{d}(?![\d-])"]  # '12-17(목)' 처럼 연도 없이 쓴 경우
    if any(re.search(p, text or "") for p in pats):
        return True
    # 범위 끝을 일만 적은 경우: '12월 14일(월)~17일(목)', '1월 7일~11일'
    return bool(re.search(rf"(?<!\d)0?{m}\s*월\s*\d{{1,2}}\s*일[^~\n]{{0,12}}~\s*0?{d}\s*일", text or ""))


def check_not(answer, f):
    """f["not"] 의 말이 답에 나오면 X. 단 같은 줄에 f["unless"] 의 말(마감·지났음 등)이 있으면
    '이미 마감됐다'고 바르게 안내한 것으로 보고 봐준다."""
    for line in re.split(r"\n|(?<=[요다]\.)\s|(?<=[!?])\s", answer or ""):
        l = norm(line)
        if any(norm(x) in l for x in f["not"]):
            if not any(norm(u) in l for u in f.get("unless", [])):
                return False
    return True


def check_fact(answer, f):
    if "not" in f:
        return check_not(answer, f)
    if "date" in f:
        return date_found(answer, f["date"])
    a = norm(answer)
    return any(norm(x) in a for x in f["any"])


def _want(q):
    """정답 공지 묶음. board 가 '*' 이면 게시판은 보지 않고 글번호만 맞춘다."""
    return {("*" if q["board"] == "*" else q["board"], p) for p in q["post_ids"]}


def _key(q, url):
    b, p = post_key(url)
    return ("*" if q["board"] == "*" else b, p)


def grade_one(q, res):
    """res: chat.answer() 가 돌려준 결과(dict). 채점 결과 dict 를 돌려준다."""
    ans = res.get("answer", "")
    want = _want(q)
    src = [_key(q, s["url"]) for s in res.get("sources", [])]
    img = [_key(q, s["url"]) for s in res.get("image_notices", [])]
    if q["status"] == "none":
        link = "O" if not src else "-"  # 없는 정보는 링크가 없어도 정답
    elif want & set(src):
        link = "O"
    elif want & set(img):
        link = "△"
    else:
        link = "X"
    facts = [(f["label"], check_fact(ans, f)) for f in q["facts"]]
    hit = sum(ok for _, ok in facts)
    if q["status"] == "none":  # 없는 정보: '모른다'고 했는지만 본다 (참고 링크를 붙여도 감점 없음)
        return {"id": q["id"], "link": "-", "facts": facts, "fact_hit": hit, "fact_total": len(facts),
                "score": 1.0 if hit else 0.0, "answer": ans}
    score = (1.0 if link == "O" else 0.5 if link == "△" else 0.0) * 0.5
    score += (hit / len(facts) if facts else 1.0) * 0.5
    return {"id": q["id"], "link": link, "facts": facts, "fact_hit": hit, "fact_total": len(facts),
            "score": round(score, 2), "answer": ans}


def report(rows, title, path):
    lines = [f"# {title}", "", f"만든 시각: {datetime.now():%Y-%m-%d %H:%M}", ""]
    total = sum(r["score"] for r in rows)
    lines += [f"**총점: {total:.1f} / {len(rows)}** (문제당 1점 = 링크 0.5 + 핵심 사실 0.5)", "",
              "| 번호 | 링크 | 사실 | 점수 | 빠진 사실 |", "|---|---|---|---|---|"]
    for r in rows:
        miss = ", ".join(l for l, ok in r["facts"] if not ok) or "-"
        lines.append(f"| {r['id']} | {r['link']} | {r['fact_hit']}/{r['fact_total']} | {r['score']} | {miss} |")
    lines += ["", "## 답 전문", ""]
    for r in rows:
        lines += [f"### {r['id']}", "", r["answer"].strip() or "(빈 답)", ""]
    open(path, "w", encoding="utf-8").write("\n".join(lines))
    print("\n".join(lines[:len(rows) + 8]))
    print(f"\n보고서: {path}")


def cmd_search(args):
    """AI 없이 검색만 돌려 정답 공지가 몇 등에 나오는지 본다 (무료)."""
    from search import get_searcher
    today, qs = load_questions(args.only)
    s = get_searcher()
    lines = ["# 검색 시험 (AI 안 씀, 무료)", "", f"만든 시각: {datetime.now():%Y-%m-%d %H:%M} · 기준일 {today}", "",
             "| 번호 | 질문 | 정답 순위 | 정답 종류 | 1등 공지 |", "|---|---|---|---|---|"]
    top1 = top3 = top8 = n = 0
    for q in qs:
        if q["status"] == "none":
            continue
        n += 1
        hits = s.search(q["question"], k=8, today=today)
        want = _want(q)
        rank, kind = None, ""
        for i, h in enumerate(hits):
            if ("*" if q["board"] == "*" else h["board"], h["post_id"]) in want:
                rank, kind = i + 1, h["kind"]
                break
        top1 += rank == 1
        top3 += bool(rank and rank <= 3)
        top8 += bool(rank)
        first = f"{hits[0]['post_id']} {hits[0]['title'][:30]}" if hits else "-"
        lines.append(f"| {q['id']} | {q['question']} | {rank or '8등 밖'} | {kind or '-'} | {first} |")
    lines[4:4] = [f"**1등 {top1}/{n} · 3등 안 {top3}/{n} · 8등 안(AI가 보는 범위) {top8}/{n}**", ""]
    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, f"search_{datetime.now():%Y%m%d_%H%M}.md")
    open(path, "w", encoding="utf-8").write("\n".join(lines))
    print("\n".join(lines))
    print(f"\n보고서: {path}")


def cmd_chat(args):
    today, qs = load_questions(args.only)
    qs = [q for q in qs if q["status"] != "ocr_pending"]
    est = len(qs) * WON_PER_Q
    print(f"문제 {len(qs)}개 (OCR 기다리는 문제 제외) · 예상 비용 약 {est:.0f}원 · 예상 시간 약 {len(qs) * 6 // 60 + 1}분")
    if not args.yes:
        print("실제로 돌리려면 끝에 --yes 를 붙이세요. (지금은 AI를 부르지 않았어요)")
        return
    import chat
    if not chat.has_key():
        sys.exit("API 키(.env)가 없어요. ./setup-key.sh 를 먼저 실행하세요.")
    os.makedirs(OUT_DIR, exist_ok=True)
    raw = os.path.join(OUT_DIR, f"chat_{datetime.now():%Y%m%d_%H%M}.jsonl")
    rows, won = [], 0.0
    with open(raw, "w", encoding="utf-8") as f:
        for q in qs:
            res = chat.answer(q["question"], today=today)
            res["id"] = q["id"]
            f.write(json.dumps(res, ensure_ascii=False) + "\n")
            won += (res.get("usage") or {}).get("cost_krw", 0)
            r = grade_one(q, res)
            rows.append(r)
            print(f"{q['id']} 링크 {r['link']} 사실 {r['fact_hit']}/{r['fact_total']}  ({res['seconds']}초)")
    print(f"\n실제 비용 약 {won:.1f}원 · 원본 답: {raw}")
    report(rows, "챗봇 시험 결과", raw.replace(".jsonl", ".md"))


def cmd_grade(args):
    today, qs = load_questions(args.only)
    by_id = {q["id"]: q for q in qs}
    rows = []
    for line in open(args.file, encoding="utf-8"):
        res = json.loads(line)
        if res.get("id") in by_id:
            rows.append(grade_one(by_id[res["id"]], res))
    report(rows, "챗봇 시험 결과 (다시 채점)", args.file.replace(".jsonl", "_regrade.md"))


def main():
    p = argparse.ArgumentParser(description="챗봇 시험 채점기")
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("search"); a.add_argument("--only")
    a.set_defaults(fn=cmd_search)
    b = sub.add_parser("chat"); b.add_argument("--only"); b.add_argument("--yes", action="store_true")
    b.set_defaults(fn=cmd_chat)
    c = sub.add_parser("grade"); c.add_argument("file"); c.add_argument("--only")
    c.set_defaults(fn=cmd_grade)
    args = p.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
