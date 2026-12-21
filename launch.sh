#!/usr/bin/env bash
# เปิดเกม “สวนสนุกเด็กน้อย / Kids Fun Garden” เป็นหน้าต่างแอปด้วย Chrome
# ใช้โปรไฟล์แยกเฉพาะเกม + เปิด --enable-speech-dispatcher เพื่อให้เสียงพูดภาษาไทยทำงาน
set -u
URL="http://localhost:8765/"

# 1) ให้แน่ใจว่าเว็บเซิร์ฟเวอร์ในเครื่องทำงานอยู่
if command -v systemctl >/dev/null 2>&1; then
  systemctl --user start kids-edu-game.service >/dev/null 2>&1 || true
fi
for _ in $(seq 1 40); do
  if curl -fsS -o /dev/null --max-time 1 "$URL"; then break; fi
  sleep 0.25
done

# 2) เปิด Chrome ในโหมดแอป (หน้าต่างเดี่ยว ไม่มีแถบที่อยู่) พร้อมเสียงไทย
PROFILE="$HOME/.local/share/kids-edu-game/chrome-profile"
mkdir -p "$PROFILE"
exec google-chrome-stable \
  --enable-speech-dispatcher \
  --test-type \
  --user-data-dir="$PROFILE" \
  --class=KidsFunGarden \
  --app="$URL" \
  --no-first-run \
  --no-default-browser-check \
  --disable-session-crashed-bubble \
  --disable-features=Translate,TranslateUI \
  --password-store=basic \
  --start-maximized
