# -*- coding: utf-8 -*-
"""챗봇 웹 서버. 화면(web/ 폴더)을 보여 주고, 질문을 받아 답을 돌려준다.

실행:  .venv/bin/python server.py   ->  브라우저에서 http://localhost:8010

주소
  GET  /                 채팅 화면 (web/index.html)
  GET  /popup-demo.html  학교 사이트 위에 떠 있는 아이콘 팝업 예시
  GET  /widget/...       채팅 위젯 파일 (다른 사이트에 붙일 때 쓰는 js/css)
  POST /api/chat         {"question": "...", "history": [...]} -> 답 + 원문 링크
  GET  /api/search?q=... 검색 결과만 (AI 안 부름, 비용 0)
"""
import json
import mimetypes
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import chat
from search import get_searcher

ROOT = os.path.dirname(os.path.abspath(__file__))
WEB = os.path.join(ROOT, "web")
PORT = int(os.environ.get("PORT", "8010"))


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body: bytes, ctype="application/json; charset=utf-8"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        # 나중에 학교 사이트 등 다른 주소에서 위젯이 이 서버를 부를 수 있게 허용
        self.send_header("Access-Control-Allow-Origin", "*")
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
            return self._json(200, {"ok": True, "notices": len(get_searcher().docs), "ai_key": chat.has_key()})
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
        if urlparse(self.path).path != "/api/chat":
            return self._send(404, b"not found", "text/plain")
        try:
            n = int(self.headers.get("Content-Length", 0))
            data = json.loads(self.rfile.read(min(n, 100_000)) or b"{}")
            q = (data.get("question") or "").strip()
            if not q:
                return self._json(400, {"error": "질문이 비어 있어요."})
            return self._json(200, chat.answer(q, data.get("history") or []))
        except Exception as e:  # 화면에는 짧게, 터미널에는 자세히
            print("오류:", repr(e), file=sys.stderr)
            return self._json(500, {"error": "답을 만드는 중 문제가 생겼어요. 잠시 후 다시 시도해 주세요."})

    def log_message(self, fmt, *args):
        if "/api/" in (args[0] if args else ""):
            sys.stderr.write("%s\n" % (fmt % args))


if __name__ == "__main__":
    print("공지 색인 만드는 중...")
    s = get_searcher()
    print(f"공지 {len(s.docs)}개 준비 완료. AI 키: {'있음' if chat.has_key() else '없음 (검색만 동작)'}")
    print(f"브라우저에서 http://localhost:{PORT} 를 여세요. 끄려면 Ctrl+C")
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
