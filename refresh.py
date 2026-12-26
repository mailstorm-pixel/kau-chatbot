# -*- coding: utf-8 -*-
"""새 공지 자동 수집: 한 번 실행하면 아래 4단계를 차례로 한다. 정해진 시간마다 자동으로 돌리는 것은 schedule.sh 가 맡는다.

  1) run.py update      일반공지·학사공지의 최신 글 확인 → 새 글 추가, 고친 글 갱신
  2) attach.py run      새 글의 첨부파일(hwp·pdf·엑셀 등) 글자 뽑기 (0원)
  3) ocr.py run         새 글의 그림 글자 읽기 (AI, 돈 듦)
  4) attach.py ocr      첨부 그림·스캔 PDF 글자 읽기 (AI, 돈 듦)

실행 예
  .venv/bin/python refresh.py             전부 하기
  .venv/bin/python refresh.py --no-ai     1·2단계만 (돈 안 듦)
  .venv/bin/python refresh.py --pages 5   최신 5페이지까지 확인 (기본 3)

안전장치
- 이미 읽은 그림·첨부는 건너뛰므로, 새 글이 없으면 AI 비용은 0원이다.
- 한 번에 AI로 읽는 공지는 --max-ai (기본 40개, 최신 글부터)까지만. 넘치면 다음 실행 때 이어서 한다.
- 이전 실행이 아직 도는 중이면 새로 시작하지 않는다 (data/refresh.lock).
- 한 단계가 실패해도 다음 단계는 계속하고, 마지막에 요약을 보여 준다 (실패가 있으면 종료 코드 1).
- 결과는 data/refresh.log 에 쌓인다.
- 챗봇 서버는 1분마다 DB 변경을 확인해 색인을 다시 만들므로, 서버를 껐다 켤 필요가 없다.
"""
import argparse
import fcntl
import os
import subprocess
import sys
import time
from datetime import date, datetime, timedelta

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(ROOT, "data")
LOG = os.path.join(DATA, "refresh.log")
LOCK = os.path.join(DATA, "refresh.lock")
STATE = os.path.join(DATA, "refresh.last")  # 마지막으로 성공한 시각 (확인용)
COLLECTED = os.path.join(DATA, "refresh.collected")  # '새 글 수집' 단계만 마지막으로 성공한 시각 (devnote.py 의 멈춤 알림이 씀)


def say(msg, logf=None):
    line = f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}"
    print(line, flush=True)
    if logf:
        logf.write(line + "\n")
        logf.flush()


def step(name, args, logf, timeout):
    """한 단계 실행. 출력은 화면과 로그에 같이 남긴다. (이름, 성공 여부, 마지막 몇 줄) 반환."""
    say(f"▶ {name} 시작", logf)
    t0 = time.time()
    tail = []
    try:
        p = subprocess.Popen([sys.executable, "-u", *args], cwd=ROOT, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True, errors="replace")
        deadline = t0 + timeout
        for line in p.stdout:
            line = line.rstrip("\n")
            logf.write(line + "\n")
            tail.append(line)
            tail = tail[-6:]
            if time.time() > deadline:
                p.kill()
                raise TimeoutError(f"{timeout // 60}분 넘어서 중단")
        code = p.wait()
        ok = code == 0
        err = None if ok else f"종료 코드 {code}"
    except Exception as e:
        ok, err = False, f"{type(e).__name__}: {e}"
    logf.flush()
    say(f"{'✔' if ok else '✘'} {name} {'끝' if ok else '실패 — ' + err} ({time.time() - t0:.0f}초)", logf)
    return name, ok, tail


def main():
    ap = argparse.ArgumentParser(description="새 공지 자동 수집")
    ap.add_argument("--pages", type=int, default=3, help="게시판마다 최신 몇 페이지를 볼지 (기본 3)")
    ap.add_argument("--days", type=int, default=365, help="그림·첨부를 읽을 글의 범위: 최근 며칠 (기본 365)")
    ap.add_argument("--no-ai", action="store_true", help="AI 로 읽는 단계(그림·스캔 글자)는 건너뛰기")
    ap.add_argument("--max-ai", type=int, default=40, help="한 번에 AI 로 읽을 공지 최대 개수 (기본 40, 최신 글부터)")
    a = ap.parse_args()

    os.makedirs(DATA, exist_ok=True)
    lock = open(LOCK, "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print("이전 실행이 아직 도는 중이라 이번에는 건너뜁니다.")
        return 0

    since = (date.today() - timedelta(days=a.days)).isoformat()
    results = []
    with open(LOG, "a", encoding="utf-8") as logf:
        say(f"===== 새 공지 수집 시작 (최신 {a.pages}페이지, 그림·첨부는 {since} 이후) =====", logf)
        results.append(step("1 새 글 수집", ["run.py", "update", "--pages", str(a.pages)], logf, 30 * 60))
        if results[0][1]:
            with open(COLLECTED, "w") as f:
                f.write(datetime.now().isoformat(timespec="seconds"))
        results.append(step("2 첨부 글자 뽑기", ["attach.py", "run", "--since", since], logf, 30 * 60))
        if a.no_ai:
            say("AI 단계는 --no-ai 라서 건너뜀", logf)
        else:
            results.append(step("3 그림 글자 읽기", ["ocr.py", "run", "--since", since, "--limit", str(a.max_ai)],
                                logf, 60 * 60))
            results.append(step("4 첨부 그림·스캔 읽기", ["attach.py", "ocr", "--since", since, "--limit", str(a.max_ai)],
                                logf, 60 * 60))
        bad = [r for r in results if not r[1]]
        say("===== 요약 =====", logf)
        for name, ok, tail in results:
            say(f"  {'성공' if ok else '실패'}: {name}", logf)
            if not ok:
                for t in tail[-3:]:
                    say(f"      {t}", logf)
        if not bad:
            with open(STATE, "w") as f:
                f.write(datetime.now().isoformat(timespec="seconds"))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
