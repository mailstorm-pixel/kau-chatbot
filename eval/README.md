# 챗봇 시험 (eval)

- `questions.json` : 시험 문제 58개 (기준일 2026-12-12). Q01~Q37 일반 질문, D01~D11 날짜·목록형 질문(오늘 날짜와 신청 기간 비교), C01~C04 학사일정 추론형(종강일·주차), E01~E06 추론 일반화(아무 주차·남은 날짜·다음 학기). 문제마다 정답 공지 글번호와 답에 꼭 들어가야 할 핵심 사실.
  - status: `text` 본문 글에 답 / `ocr` 그림 글자 읽기 결과에 답(이미 읽힘) / `ocr_pending` 아직 안 읽힌 그림 속에 답(채점에서 빠짐) / `none` 공지에 없는 정보(모른다고 해야 정답)
- `grade.py` : 채점기
  - `.venv/bin/python eval/grade.py search` → 무료. 검색이 정답 공지를 찾는지만 확인
  - `.venv/bin/python eval/grade.py chat` → 비용 어림만 (AI 안 부름)
  - `.venv/bin/python eval/grade.py chat --yes` → 실제 채점 (58문제 × 약 2.6원 ≈ 150원, 약 6분)
  - `.venv/bin/python eval/grade.py grade eval/results/chat_….jsonl` → 저장된 답 다시 채점 (무료)
- 결과는 `eval/results/` 에 날짜별 파일로 남음.
- 새 학기 공지가 올라오면 questions.json 의 글번호·날짜를 새 공지로 바꿔야 함 (날짜가 들어간 문제가 많음).
- 사실 채점 종류: `date`(날짜), `any`(이 중 하나), `not`(이 말이 나오면 틀림, 단 같은 줄에 `unless`의 말(마감·지났음 등)이 있으면 '마감됐다'고 바르게 안내한 것으로 봐줌).
- board 가 `*` 인 문제는 게시판 상관없이 글번호만 맞으면 링크 정답.
- 시험 문제와 답은 채점에만 쓰고 챗봇 코드에는 절대 넣지 않음 (대회 규칙: 평가 문항 답 사전 입력은 부정행위).
