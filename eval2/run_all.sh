#!/bin/bash
# 맥북에서 한 번에 돌리는 비교 시험. 사용: bash eval2/run_all.sh <DB경로> <.env 경로>
# 고치기 전(main) 코드와 고친 뒤(이 브랜치) 코드를 같은 DB·같은 질문으로 돌린다. API 키는 출력하지 않는다.
set -e
DB="$1"; ENVF="$2"; BR=claude/project-thread-kcsi4e
cd "$(git rev-parse --show-toplevel)"
git fetch -q origin main "$BR"
rm -rf /tmp/kau_base /tmp/kau_new
git worktree prune
git worktree add -q /tmp/kau_base origin/main
git worktree add -q /tmp/kau_new origin/"$BR"
(cd /tmp/kau_new && git checkout -q -B "$BR")
for d in /tmp/kau_base /tmp/kau_new; do cp "$ENVF" $d/.env; mkdir -p $d/data; done
export KAU_DB_PATH="$DB"
PY="$(pwd)/.venv/bin/python"
# eval2 폴더는 main 에 없으니 고친 뒤 쪽 것을 base 에도 복사(시험 도구일 뿐 챗봇 코드 아님)
mkdir -p /tmp/kau_base/eval2 && cp /tmp/kau_new/eval2/*.py /tmp/kau_new/eval2/*.json /tmp/kau_base/eval2/
echo "== 새 질문(eval3) · 고치기 전";   (cd /tmp/kau_base && $PY eval2/run_eval2.py --yes --set questions3.json --tag e3_base | tail -1)
echo "== 새 질문(eval3) · 고친 뒤";     (cd /tmp/kau_new  && $PY eval2/run_eval2.py --yes --set questions3.json --tag e3_new  | tail -1)
echo "== eval2 · 고친 뒤";              (cd /tmp/kau_new  && $PY eval2/run_eval2.py --yes --set questions2.json --tag e2_new  | tail -1)
echo "== eval(58) · 고친 뒤";           (cd /tmp/kau_new  && $PY eval/grade.py chat --yes | tail -3)
cp /tmp/kau_base/eval2/results/e3_base_*.jsonl /tmp/kau_new/eval2/results/
cd /tmp/kau_new && git add eval2/results/*.jsonl eval/results/chat_*.jsonl
git -c user.name="claude-eval" -c user.email="noreply@anthropic.com" commit -q -m "재채점 시험 결과(원본 답) — 고치기 전/후

Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_01CT7tQ33vvDbErYAt9qa4S9"
git push -q origin "$BR" && echo "푸시 완료"
