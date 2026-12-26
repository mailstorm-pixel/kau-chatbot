# -*- coding: utf-8 -*-
"""개발할 때만 보이는 알림: 새 공지 수집이 하루 넘게 멈추면 채팅 화면 맨 위에 띠를 띄운다. AI 를 부르지 않는다(0원).

공개·제출용 화면에 새어 나가지 않게 두 조건을 모두 만족할 때만 만든다.
- 환경 변수 KAU_DEV=1 (맥북의 .env 에만 적는다. .env 는 GitHub 에 올라가지 않아서, 다른 곳에서 켜면 기본으로 꺼져 있다)
- 주소창이 localhost / 127.0.0.1
띠는 서버가 index.html 에 끼워 넣는다. 꺼져 있으면 페이지에 관련 글자가 하나도 없고, 학교 사이트에 붙이는 위젯(web/widget)과도 무관하다.
"""
import os
from datetime import datetime, timedelta

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
STALE = timedelta(hours=24)


def enabled(host: str) -> bool:
    return os.environ.get("KAU_DEV") == "1" and (host or "").rsplit(":", 1)[0].lower() in ("localhost", "127.0.0.1")


def last_collected(data=DATA):
    """새 글 수집이 마지막으로 성공한 시각. 기록이 없거나 읽을 수 없으면 None."""
    for name in ("refresh.collected", "refresh.last"):  # 앞의 것은 이 기능과 함께 생겨서, 없으면 예전 기록을 쓴다
        try:
            with open(os.path.join(data, name), encoding="utf-8") as f:
                return datetime.fromisoformat(f.read().strip())
        except (OSError, ValueError):
            continue
    return None


def message(now=None, data=DATA) -> str:
    """수집이 멈췄으면 알림 문장, 정상이면 ''."""
    now, last = now or datetime.now(), last_collected(data)
    if last is None:
        return "새 공지 수집이 성공한 기록이 없어요."
    if now - last <= STALE:
        return ""
    return f"공지가 {last.month}월 {last.day}일 {last:%H:%M}까지만 반영됐어요. 새 공지 수집이 {(now - last).days}일째 멈춰 있어요."


def add_banner(page: bytes, host: str, now=None, data=DATA) -> bytes:
    msg = message(now, data) if enabled(host) else ""
    if not msg:
        return page
    bar = ('<div role="status" style="position:fixed;top:0;left:0;right:0;z-index:9999;padding:8px 16px;background:#b42318;color:#fff;'
           f'font-size:14px;text-align:center">[개발용] {msg} 터미널에서 ./schedule.sh status 로 확인하세요.</div>')
    return page.replace(b"<body>", b"<body>" + bar.encode("utf-8"), 1)
