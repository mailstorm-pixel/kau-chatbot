# 챗봇 시험 (eval)

- `questions.json` : 시험 문제 36개 (기준일 2026-12-12). 문제마다 정답 공지 글번호와 답에 꼭 들어가야 할 핵심 사실.
  - status: `text` 본문 글에 답 / `ocr` 그림 글자 읽기 결과에 답(이미 읽힘) / `ocr_pending` 아직 안 읽힌 그림 속에 답(채점에서 빠짐) / `none` 공지에 없는 정보(모른다고 해야 정답)
- `grade.py` : 채점기
  - `.venv/bin/python eval/grade.py search` → 무료. 검색이 정답 공지를 찾는지만 확인
  - `.venv/bin/python eval/grade.py chat` → 비용 어림만 (AI 안 부름)
  - `.venv/bin/python eval/grade.py chat --yes` → 실제 채점 (34문제 × 약 2원 ≈ 70원, 약 4분)
  - `.venv/bin/python eval/grade.py grade eval/results/chat_….jsonl` → 저장된 답 다시 채점 (무료)
- 결과는 `eval/results/` 에 날짜별 파일로 남음.
- 새 학기 공지가 올라오면 questions.json 의 글번호·날짜를 새 공지로 바꿔야 함 (날짜가 들어간 문제가 많음).
