# -*- coding: utf-8 -*-
"""챗봇 웹 서버. 화면(web/ 폴더)을 보여 주고, 질문을 받아 답을 돌려준다.

실행:  .venv/bin/python server.py   ->  브라우저에서 http://localhost:8010

주소
  GET  /                 채팅 화면 (web/index.html)
  GET  /popup-demo.html  학교 사이트 위에 떠 있는 아이콘 팝업 예시
  GET  /widget/...       채팅 위젯 파일 (다른 사이트에 붙일 때 쓰는 js/css)
  POST /api/feedback     {"rating":"up|down","question","answer","comment"} -> 👍👎 기록 (data/feedback.jsonl)
  POST /api/chat         {"question": "...", "history": [...]} -> 답 + 원문 링크
  POST /api/chat/stream  같은 요청, 답이 만들어지는 대로 조금씩 보낸다 (SSE: delta/final/error 이벤트)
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
import devnote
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
        self.send_header("X-Content-Type-Options", "nosniff")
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
        if not full.startswith(WEB + os.sep) or not os.path.isfile(full):
            return self._send(404, b"not found", "text/plain")
        ctype = mimetypes.guess_type(full)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype.endswith("javascript"):
            ctype += "; charset=utf-8"
        with open(full, "rb") as f:
            page = f.read()
        if path == "index.html":  # 개발할 때만: 새 공지 수집이 멈췄으면 알림 띠를 붙인다 (기본 꺼짐, devnote.py)
            page = devnote.add_banner(page, self.headers.get("Host", ""))
        self._send(200, page, ctype)

    def do_POST(self):
        path = urlparse(self.path).path
        if path == "/api/feedback":
            return self._feedback()
        if path == "/api/chat/stream":
            return self._chat(stream=True)
        if path != "/api/chat":
            return self._send(404, b"not found", "text/plain")
        return self._chat(stream=False)

    def _read_question(self):
        """요청을 읽고 검사한다. 문제가 있으면 (None, None, (코드, 안내문))."""
        try:
            n = int(self.headers.get("Content-Length", 0))
            data = json.loads(self.rfile.read(min(max(n, 0), 100_000)) or b"{}")
        except (ValueError, UnicodeDecodeError):
            return None, None, (400, "잘못된 요청이에요.")
        if not isinstance(data, dict):
            return None, None, (400, "잘못된 요청이에요.")
        q = data.get("question")
        if not isinstance(q, str):
            return None, None, (400, "질문이 비어 있어요.")
        _, why = guard.screen(q)
        if why in (guard.MSG_EMPTY, guard.MSG_TOO_LONG.format(n=guard.max_question_chars())):
            return None, None, (400, why)  # 빈 질문·너무 긴 질문: 횟수에 세지 않고 바로 안내
        ok, msg = guard.check(guard.client_ip(self))
        if not ok:
            return None, None, (429, msg)
        return q, guard.clean_history(data.get("history")), None

    def _chat(self, stream):
        q, hist, err = self._read_question()
        if err:
            if stream:
                return self._sse_headers_and([("error", {"error": err[1], "status": err[0]})])
            return self._json(err[0], {"error": err[1]})
        try:
            if not stream:
                r = chat.answer(q, hist)
                guard.add_cost(chat.total_cost_krw(r))
                return self._json(200, r)
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("X-Accel-Buffering", "no")  # 호스팅 서비스 앞단이 글자를 모아 두지 않게
            org = guard.allowed_origin(self.headers.get("Origin", ""), PORT)
            if org:
                self.send_header("Access-Control-Allow-Origin", org)
                self.send_header("Vary", "Origin")
            self.end_headers()
            self._event("start", {})
            r = chat.answer(q, hist, on_delta=lambda t: self._event("delta", {"text": t}))
            guard.add_cost(chat.total_cost_krw(r))
            self._event("final", r)
        except (BrokenPipeError, ConnectionResetError):
            pass  # 답을 만드는 도중 사용자가 창을 닫음
        except Exception as e:  # 화면에는 짧게, 터미널에는 자세히
            print("오류:", repr(e), file=sys.stderr)
            msg = "답을 만드는 중 문제가 생겼어요. 잠시 후 다시 시도해 주세요."
            if stream:
                try:
                    self._event("error", {"error": msg})
                except Exception:
                    pass
            else:
                self._json(500, {"error": msg})

    def _event(self, name, obj):
        self.wfile.write(("event: %s\ndata: %s\n\n" % (name, json.dumps(obj, ensure_ascii=False))).encode("utf-8"))
        self.wfile.flush()

    def _sse_headers_and(self, events):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        org = guard.allowed_origin(self.headers.get("Origin", ""), PORT)
        if org:
            self.send_header("Access-Control-Allow-Origin", org)
            self.send_header("Vary", "Origin")
        self.end_headers()
        for name, obj in events:
            self._event(name, obj)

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
    if os.environ.get("KAU_DEV") == "1" and devnote.message():
        print("[개발용 알림]", devnote.message())
    print(f"브라우저에서 http://localhost:{PORT} 를 여세요. 끄려면 Ctrl+C")
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
