# -*- coding: utf-8 -*-
"""챗봇 웹 서버. 화면(web/ 폴더)을 보여 주고, 질문을 받아 답을 돌려준다.

실행:  .venv/bin/python server.py   ->  브라우저에서 http://localhost:8010

주소
  GET  /                 채팅 화면 (web/index.html)
  GET  /popup-demo.html  학교 사이트 위에 떠 있는 아이콘 팝업 예시
  GET  /widget/...       채팅 위젯 파일 (다른 사이트에 붙일 때 쓰는 js/css)
  POST /api/feedback     {"rating":"up|down","question","answer","comment"} -> 👍👎 기록 (data/feedback.jsonl)
  POST /api/chat         {"question": "...", "history": [...]} -> 답 + 원문 링크
  GET  /api/search?q=... 검색 결과만 (AI 안 부름, 비용 0)
"""
import json
import mimetypes
import os
import sys
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import chat
import guard
from search import get_searcher

ROOT = os.path.dirname(os.path.abspath(__file__))
WEB = os.path.join(ROOT, "web")
FEEDBACK_LOG = os.path.join(ROOT, "data", "feedback.jsonl")
PORT = int(os.environ.get("PORT", "8010"))


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body: bytes, ctype="application/json; charset=utf-8"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        # 나중에 학교 사이트 등 다른 주소에서 위젯이 이 서버를 부를 수 있게 허용
        org = guard.allowed_origin(self.headers.get("Origin", ""), PORT)  # 허용한 사이트에서만 부를 수 있다 (guard.py 참고)
        if org:
            self.send_header("Access-Control-Allow-Origin", org)
            self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code, obj):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"))

    def do_OPTIONS(self):
        self._send(204, b"")

    def do_GET(self):
        url = urlparse(self.path)
        if url.path == "/api/search":
            q = parse_qs(url.query).get("q", [""])[0]
            hits = get_searcher().search(q, k=8)
            return self._json(200, [{k: h[k] for k in ("title", "url", "posted_at", "board", "kind", "score")}
                                    for h in hits])
        if url.path == "/api/health":
            return self._json(200, {"ok": True, "notices": len(get_searcher().docs), "ai_key": chat.has_key(), "spent_krw_today": guard.spent()})
        path = "index.html" if url.path in ("", "/") else url.path.lstrip("/")
        full = os.path.normpath(os.path.join(WEB, path))
        if not full.startswith(WEB) or not os.path.isfile(full):
            return self._send(404, b"not found", "text/plain")
        ctype = mimetypes.guess_type(full)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype.endswith("javascript"):
            ctype += "; charset=utf-8"
        with open(full, "rb") as f:
            self._send(200, f.read(), ctype)

    def do_POST(self):
        path = urlparse(self.path).path
        if path == "/api/feedback":
            return self._feedback()
        if path != "/api/chat":
            return self._send(404, b"not found", "text/plain")
        try:
            n = int(self.headers.get("Content-Length", 0))
            data = json.loads(self.rfile.read(min(n, 100_000)) or b"{}")
            q = (data.get("question") or "").strip()
            if not q:
                return self._json(400, {"error": "질문이 비어 있어요."})
            ok, msg = guard.check(guard.client_ip(self))
            if not ok:
                return self._json(429, {"error": msg})
            r = chat.answer(q, guard.clean_history(data.get("history")))
            guard.add_cost((r.get("usage") or {}).get("cost_krw", 0) + (r.get("rewrite") or {}).get("cost_krw", 0))
            return self._json(200, r)
        except Exception as e:  # 화면에는 짧게, 터미널에는 자세히
            print("오류:", repr(e), file=sys.stderr)
            return self._json(500, {"error": "답을 만드는 중 문제가 생겼어요. 잠시 후 다시 시도해 주세요."})

    def _feedback(self):
        """👍👎 기록. 질문·답·평가·짧은 의견만 data/feedback.jsonl 에 한 줄로 남긴다(접속 주소·기기 정보는 저장하지 않음)."""
        try:
            n = int(self.headers.get("Content-Length", 0))
            d = json.loads(self.rfile.read(min(n, 30_000)) or b"{}")
            if d.get("rating") not in ("up", "down") or not str(d.get("question", "")).strip():
                return self._json(400, {"error": "잘못된 요청이에요."})
            if not guard.check_feedback(guard.client_ip(self)):
                return self._json(429, {"error": "잠시 후 다시 눌러 주세요."})
            titles = [str(t)[:120] for t in (d.get("sources") or [])[:6] if isinstance(t, str)]
            row = {"time": datetime.now().isoformat(timespec="seconds"), "rating": d["rating"],
                   "question": str(d["question"])[:300], "answer": str(d.get("answer", ""))[:1500],
                   "comment": str(d.get("comment", ""))[:200], "kind": str(d.get("kind", ""))[:20], "sources": titles}
            os.makedirs(os.path.dirname(FEEDBACK_LOG), exist_ok=True)
            with open(FEEDBACK_LOG, "a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
            return self._json(200, {"ok": True})
        except Exception as e:
            print("피드백 오류:", repr(e), file=sys.stderr)
            return self._json(500, {"error": "기록하지 못했어요."})

    def log_message(self, fmt, *args):
        if "/api/" in (args[0] if args else ""):
            sys.stderr.write("%s\n" % (fmt % args))


if __name__ == "__main__":
    guard.init(chat.USAGE_LOG, chat.USD_KRW)
    lim = guard.limits()
    print(f"안전장치: IP당 분당 {lim['per_min']}회·하루 {lim['per_day']}회, 하루 비용 상한 {lim['budget']:.0f}원 (오늘 이미 {guard.spent()}원 사용)")
    print("공지 색인 만드는 중...")
    s = get_searcher()
    print(f"공지 {len(s.docs)}개 준비 완료. AI 키: {'있음' if chat.has_key() else '없음 (검색만 동작)'}")
    print(f"브라우저에서 http://localhost:{PORT} 를 여세요. 끄려면 Ctrl+C")
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
