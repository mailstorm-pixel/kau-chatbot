#!/bin/bash
# 맥북에서 나머지 회귀 시험만 다시 돌린다 (병렬 2개 + 429 재시도). 사용: bash eval2/run_rest.sh <DB경로> <.env 경로>
set -e
DB="$1"; ENVF="$2"; BR=claude/project-thread-kcsi4e
cd "$(git rev-parse --show-toplevel)"
git fetch -q origin "$BR"
rm -rf /tmp/kau_new; git worktree prune
git worktree add -q /tmp/kau_new origin/"$BR"; (cd /tmp/kau_new && git checkout -q -B "$BR")
cp "$ENVF" /tmp/kau_new/.env; mkdir -p /tmp/kau_new/data
export KAU_DB_PATH="$DB"; PY="$(pwd)/.venv/bin/python"; cd /tmp/kau_new
echo "== eval2 · 고친 뒤";    $PY eval2/run_eval2.py --yes --set questions2.json --tag e2_new --workers 2 2>&1 | tail -3
echo "== eval3 · 고친 뒤(2000자)"; $PY eval2/run_eval2.py --yes --set questions3.json --tag e3_new2 --workers 2 2>&1 | tail -3
echo "== eval(58) · 고친 뒤"; $PY eval/grade.py chat --yes 2>&1 | tail -4
git add -f eval2/results/*.jsonl eval/results/chat_*.jsonl eval/results/chat_*.md
git -c user.name="claude-eval" -c user.email="noreply@anthropic.com" commit -q -m "회귀 시험 결과(원본 답): eval2·eval3·eval58, 고친 뒤

Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_01CT7tQ33vvDbErYAt9qa4S9"
git push -q origin "$BR" && echo "푸시 완료"
