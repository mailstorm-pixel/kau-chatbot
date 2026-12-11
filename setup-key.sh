#!/bin/bash
# Claude API 키를 .env 파일에 저장한다. 입력하는 글자는 화면에 보이지 않는다.
# .env 는 .gitignore 에 들어 있어서 GitHub 에 올라가지 않는다.
cd "$(dirname "$0")"
echo "Claude API 키를 붙여 넣고 Enter 를 누르세요 (화면에 안 보이는 게 정상이에요):"
read -rs KEY
echo
if [[ "$KEY" != sk-ant-* ]]; then
  echo "키는 sk-ant- 로 시작해야 해요. 다시 실행해 주세요."; exit 1
fi
grep -v '^ANTHROPIC_API_KEY=' .env 2>/dev/null > .env.tmp
echo "ANTHROPIC_API_KEY=$KEY" >> .env.tmp
mv .env.tmp .env && chmod 600 .env
echo "저장했어요. (키 끝 4자리: ${KEY: -4})"
