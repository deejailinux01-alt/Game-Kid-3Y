#!/usr/bin/env python3
"""เว็บเซิร์ฟเวอร์เกม สวนสนุกเด็กน้อย + TTS ภาษาไทย/อังกฤษ ในเครื่อง

- เสิร์ฟไฟล์เกมแบบ static จากโฟลเดอร์เดียวกับไฟล์นี้
- GET /say?lang=th|en&text=...  -> พูดข้อความผ่าน speech-dispatcher (spd-say)
  ใช้เฉพาะคำขอจากเครื่องนี้ (127.0.0.1 / ::1) เพื่อให้เสียงออกลำโพงเครื่องนี้
- ใช้เป็นทางเลือกเมื่อเบราว์เซอร์ไม่มีเสียงพูดภาษาไทย (Chrome Linux ปกติ)
"""
import hashlib
import os
import re
import subprocess
import tempfile
import threading
import time
import urllib.parse
import urllib.request
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

ROOT = os.path.dirname(os.path.abspath(__file__))
HOST = "127.0.0.1"
PORT = 8765
MAX_TEXT = 220

# เสียงพูดไทย/อังกฤษคุณภาพดีจาก Google Translate TTS (ต้องใช้อินเทอร์เน็ต)
# แคชไฟล์ mp3 ไว้ในเครื่อง เพื่อลดการเรียกซ้ำและเล่นได้เร็วขึ้น
TTS_CACHE = os.path.join(tempfile.gettempdir(), "kids-edu-tts")
GOOGLE_TTS = "https://translate.google.com/translate_tts"
UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")

_lock = threading.Lock()
_speech_gen = 0
_last_error = ""


def _speak_worker(gen, text, lang):
    global _last_error
    time.sleep(0.08)  # ให้คำสั่งยกเลิกเสียงเดิมทำงานก่อน
    with _lock:
        if gen != _speech_gen:
            return
    try:
        subprocess.run(
            ["spd-say", "-l", lang, "-r", "-15", "-p", "10", "--", text],
            timeout=40,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            check=False,
        )
    except Exception as exc:  # noqa: BLE001
        _last_error = str(exc)


def clean_tts_text(text):
    """ตัดอีโมจิ/อักขระควบคุมที่ไม่ควรอ่านออกเสียง และจำกัดความยาว"""
    text = re.sub(r"[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F\u200D]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:190]


def google_tts(text, lang):
    """ดาวน์โหลด mp3 จาก Google Translate TTS; คืน bytes หรือ None"""
    text = clean_tts_text(text)
    if not text:
        return None
    os.makedirs(TTS_CACHE, exist_ok=True)
    key = hashlib.sha1((lang + "\0" + text).encode("utf-8")).hexdigest()
    path = os.path.join(TTS_CACHE, key + ".mp3")
    if os.path.exists(path) and os.path.getsize(path) > 1000:
        with open(path, "rb") as f:
            return f.read()
    query = urllib.parse.urlencode({
        "ie": "UTF-8",
        "q": text,
        "tl": lang,
        "client": "tw-ob",
        "ttsspeed": "0.9",
    })
    req = urllib.request.Request(
        GOOGLE_TTS + "?" + query,
        headers={"User-Agent": UA, "Referer": "https://translate.google.com/"},
    )
    try:
        with urllib.request.urlopen(req, timeout=6) as r:
            data = r.read()
            ctype = r.headers.get("Content-Type", "")
        if len(data) < 1000 or "audio" not in ctype:
            return None
        with open(path, "wb") as f:
            f.write(data)
        return data
    except Exception as exc:  # noqa: BLE001
        global _last_error
        _last_error = "google_tts: " + str(exc)
        return None


def cancel_speech():
    """ยกเลิกเสียงที่กำลังพูดทั้งหมด"""
    global _speech_gen
    with _lock:
        _speech_gen += 1
    try:
        subprocess.run(
            ["spd-say", "-C"],
            timeout=3,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    except Exception:
        pass


def speak(text, lang="th"):
    """ยกเลิกเสียงเดิม แล้วพูดข้อความใหม่แบบไม่บล็อกคำขอ HTTP"""
    global _speech_gen
    with _lock:
        _speech_gen += 1
        gen = _speech_gen
    try:
        subprocess.run(
            ["spd-say", "-C"],
            timeout=3,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    except Exception:
        pass
    threading.Thread(target=_speak_worker, args=(gen, text, lang), daemon=True).start()


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=ROOT, **kwargs)

    def log_message(self, fmt, *args):
        # ลด noise แต่เก็บ request ที่สำคัญไว้ดูใน journal
        line = args[0] if args else ""
        if "/say" in line or "/tts" in line or " 4" in (args[1] if len(args) > 1 else ""):
            super().log_message(fmt, *args)

    def _local_only(self):
        return self.client_address[0] in ("127.0.0.1", "::1")

    def _send_text(self, code, body, ctype="text/plain; charset=utf-8"):
        data = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _send_bytes(self, code, data, ctype, cache="public, max-age=86400"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", cache)
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path == "/tts":
            if not self._local_only():
                self._send_text(403, "local only")
                return
            qs = parse_qs(parsed.query)
            text = (qs.get("text") or [""])[0].strip()[:MAX_TEXT]
            lang = (qs.get("lang") or ["th"])[0]
            if lang not in ("th", "en"):
                lang = "th"
            if not text:
                self._send_text(400, "missing text")
                return
            data = google_tts(text, lang)
            if data:
                self._send_bytes(200, data, "audio/mpeg")
            else:
                # อินเทอร์เน็ตใช้ไม่ได้/ถูกบล็อก: ให้เกม fallback ไปเสียงอื่นต่อ
                self._send_text(502, "tts unavailable", "text/plain; charset=utf-8")
            return
        if parsed.path == "/say":
            if not self._local_only():
                self._send_text(403, "local only")
                return
            qs = parse_qs(parsed.query)
            text = (qs.get("text") or [""])[0].strip()[:MAX_TEXT]
            lang = (qs.get("lang") or ["th"])[0]
            if lang not in ("th", "en"):
                lang = "th"
            if text:
                speak(text, lang)
            else:
                cancel_speech()
            self.send_response(204)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            return
        if parsed.path == "/tts-status":
            self._send_text(200, "ok")
            return
        return super().do_GET()

    def do_HEAD(self):
        parsed = urlparse(self.path)
        if parsed.path in ("/say", "/tts", "/tts-status"):
            self.send_response(200)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            return
        return super().do_HEAD()


if __name__ == "__main__":
    print(f"Kids Fun Garden server: http://{HOST}:{PORT}/", flush=True)
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
