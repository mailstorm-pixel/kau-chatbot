#!/bin/bash
# 맥북에서 refresh.py 를 3시간마다 자동으로 돌리게 등록/해제/확인한다. (맥 로그인 중이고 잠자기가 아닐 때, 깨어나면 바로 이어서 돈다)
#   ./schedule.sh install    등록
#   ./schedule.sh status     등록 여부와 마지막 실행 결과 보기
#   ./schedule.sh uninstall  해제
#   ./schedule.sh now        지금 한 번 돌려 보기
cd "$(dirname "$0")" || exit 1
DIR="$(pwd)"
LABEL="com.kau-chatbot.refresh"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
PY="$DIR/.venv/bin/python"
[ -x "$PY" ] || PY="$(command -v python3)"

case "$1" in
  install)
    mkdir -p "$HOME/Library/LaunchAgents" data
    cat > "$PLIST" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key><array><string>$PY</string><string>$DIR/refresh.py</string></array>
  <key>WorkingDirectory</key><string>$DIR</string>
  <key>StartInterval</key><integer>10800</integer>
  <key>RunAtLoad</key><true/>
  <key>StandardOutPath</key><string>$DIR/data/refresh.out</string>
  <key>StandardErrorPath</key><string>$DIR/data/refresh.out</string>
</dict></plist>
PL
    launchctl unload "$PLIST" 2>/dev/null
    launchctl load "$PLIST" && echo "등록했어요. 지금 한 번 돌고, 이후 3시간마다 자동으로 돌아요."
    ;;
  uninstall)
    launchctl unload "$PLIST" 2>/dev/null; rm -f "$PLIST"; echo "해제했어요."
    ;;
  now)
    "$PY" refresh.py
    ;;
  status)
    if launchctl list | grep -q "$LABEL"; then echo "등록됨: 3시간마다 자동 실행"; else echo "등록 안 됨 (./schedule.sh install)"; fi
    [ -f data/refresh.last ] && echo "마지막 성공: $(cat data/refresh.last)" || echo "아직 성공한 실행 없음"
    echo "--- 로그 끝 15줄 (data/refresh.log) ---"; tail -15 data/refresh.log 2>/dev/null
    ;;
  *)
    echo "사용법: ./schedule.sh install | status | uninstall | now"
    ;;
esac
