#!/usr/bin/env bash
set -euo pipefail

mkdir -p reports/appium
nohup appium --port 4723 > reports/appium/appium_server.log 2>&1 &
APPIUM_PID=$!
trap 'kill "$APPIUM_PID" 2>/dev/null || true' EXIT

READY=0
for i in $(seq 1 30); do
  if curl -fsS http://127.0.0.1:4723/status > /dev/null 2>&1; then
    READY=1
    break
  fi
  sleep 2
done

if [ "$READY" -ne 1 ]; then
  echo "Appium server did not become ready in time"
  cat reports/appium/appium_server.log || true
  exit 1
fi

RUN_APPIUM_LIVE=1 EYELOCK_APK_PATH="$(pwd)/mobile/android/app/build/outputs/apk/debug/app-debug.apk" \
  pytest tests/e2e/appium/test_mobile_app.py -v \
  --html=reports/appium/appium_report.html \
  --self-contained-html \
  --junitxml=reports/appium/appium_junit.xml
