#!/usr/bin/env python3
"""เว็บเซิร์ฟเวอร์เกม สวนสนุกเด็กน้อย + TTS ภาษาไทย/อังกฤษ ในเครื่อง

- เสิร์ฟไฟล์เกมแบบ static จากโฟลเดอร์เดียวกับไฟล์นี้
- GET /tts?lang=th|en&text=...  -> เสียงพูด mp3 คุณภาพธรรมชาติ
    1) Microsoft Edge Neural TTS ฟรี (เสียงไทย Niwat / อังกฤษ Emma)
       โดยใช้ไลบรารี edge-tts ที่ติดตั้งไว้ในโฟลเดอร์ .tts-libs ข้างไฟล์นี้
       แคช mp3 ถาวรที่ ~/.cache/kids-edu-game/tts
    2) ถ้า Edge ใช้ไม่ได้ (เช่นออฟไลน์/เน็ตหลุด/ช้าเกินกำหนด) fallback ไป Google Translate TTS
       (แคชที่ /tmp/kids-edu-tts)
    3) ถ้าทั้งคู่ใช้ไม่ได้ -> 502 ให้เกม fallback ไป /say (spd-say) ต่อ
- GET /say?lang=th|en&text=...  -> พูดข้อความผ่าน speech-dispatcher (spd-say)
  ใช้เฉพาะคำขอจากเครื่องนี้ (127.0.0.1 / ::1) เพื่อให้เสียงออกลำโพงเครื่องนี้
- ใช้เป็นทางเลือกเมื่อเบราว์เซอร์ไม่มีเสียงพูดภาษาไทย (Chrome Linux ปกติ)
"""
import asyncio
import hashlib
import os
import re
import subprocess
import sys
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

# ไลบรารี edge-tts และ dependencies ติดตั้งแยกไว้ในโฟลเดอร์ของโปรเจกต์ (ไม่ต้องใช้ sudo)
EDGE_LIB = os.path.join(ROOT, ".tts-libs")
if os.path.isdir(EDGE_LIB) and EDGE_LIB not in sys.path:
    sys.path.insert(0, EDGE_LIB)
try:
    import edge_tts  # type: ignore[import-not-found]
except Exception:  # noqa: BLE001
    edge_tts = None

# เสียงและจังหวะอ่าน: ไทยชายอบอุ่น (Niwat ตอบสนองเร็วสม่ำเสมอ) / อังกฤษหญิงสดใส (Emma)
# ปรับช้าลงเล็กน้อยให้เด็กฟังตามทัน • อยากเปลี่ยนเสียงไทยเป็นหญิง (Premwadee) แก้ที่ EDGE_VOICES
EDGE_VOICES = {"th": "th-TH-NiwatNeural", "en": "en-US-EmmaNeural"}
EDGE_RATES = {"th": "-8%", "en": "-8%"}
EDGE_PITCHES = {"th": "+0Hz", "en": "+0Hz"}
EDGE_ATTEMPTS = 4
EDGE_TIMEOUT = 4.0      # วินาทีต่อครั้ง
EDGE_DEADLINE = 5.5     # วินาทีรวมทั้งหมดก่อน fallback ไป Google TTS
EDGE_CACHE = os.path.join(
    os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache"),
    "kids-edu-game", "tts",
)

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


# อักขระรูปสัญลักษณ์/อีโมจิที่ไม่ควรถูกอ่านออกเสียง (คงไว้แต่ตัวอักษรไทย/อังกฤษ/ตัวเลข/วรรคตอนปกติ)
_TTS_SYMBOLS = re.compile(
    "["
    "\u200b-\u200f\u202a-\u202e\u2060-\u206f"  # อักขระล่องหน / ควบคุมทิศทาง
    "\u2190-\u21ff"                            # ลูกศร
    "\u2300-\u23ff"                            # สัญลักษณ์เทคนิค ⌚⏰
    "\u2460-\u24ff"                            # ตัวเลข/ตัวอักษรในวงกลม
    "\u25a0-\u27bf"                            # รูปทรง สัญลักษณ์ Dingbats
    "\u2900-\u297f"                            # ลูกศรเสริม
    "\u2b00-\u2bff"                            # ⭐ ⭕ ฯลฯ
    "\u3030\u303d\u3297\u3299"
    "\ufe00-\ufe0f\ufeff"                      # variation selectors / BOM
    "\uff00-\uffef"                            # อักขระ fullwidth
    "\U0001f000-\U0001faff"                    # อีโมจิ
    "\U0001fb00-\U0001fbff"
    "\U000e0020-\U000e007f"                    # emoji tag sequences
    "]+"
)


def clean_tts_text(text):
    """ตัดอีโมจิ/อักขระควบคุมที่ไม่ควรอ่านออกเสียง และจำกัดความยาว"""
    text = _TTS_SYMBOLS.sub(" ", text)
    # ขีดยาว – — ไม่ควรถูกอ่านว่า "dash" ให้กลายเป็นช่องว่างแทน
    text = text.replace("\u2013", " ").replace("\u2014", " ")
    text = re.sub(r"\s+", " ", text).strip()
    return text[:190]


def edge_tts_synth(text, lang):
    """สร้างเสียงพูดธรรมชาติด้วย Microsoft Edge Neural TTS; คืน bytes ของ mp3 หรือ None

    - ลองใหม่สูงสุด EDGE_ATTEMPTS ครั้ง (บริการบางครั้งตัดการเชื่อมต่อก่อนส่งเสียง)
    - แคชไฟล์ไว้ที่ ~/.cache/kids-edu-game/tts เพื่อเล่นซ้ำได้ทันที/ออฟไลน์
    """
    global _last_error
    text = clean_tts_text(text)
    if not text or edge_tts is None:
        return None
    lang = "en" if lang == "en" else "th"
    voice = EDGE_VOICES[lang]
    rate = EDGE_RATES[lang]
    pitch = EDGE_PITCHES[lang]
    key = hashlib.sha1(
        ("edge-v1|%s|%s|%s|%s\0%s" % (voice, rate, pitch, lang, text)).encode("utf-8")
    ).hexdigest()
    path = os.path.join(EDGE_CACHE, key + ".mp3")
    try:
        if os.path.exists(path) and os.path.getsize(path) > 1000:
            with open(path, "rb") as f:
                return f.read()
    except OSError:
        pass
    try:
        os.makedirs(EDGE_CACHE, exist_ok=True)
    except OSError as exc:
        _last_error = "edge_tts cache: " + str(exc)
        return None
    tmp = "%s.%d.%d.part" % (path, os.getpid(), threading.get_ident())

    async def _save(timeout):
        comm = edge_tts.Communicate(text, voice, rate=rate, pitch=pitch)
        await asyncio.wait_for(comm.save(tmp), timeout=timeout)

    deadline = time.monotonic() + EDGE_DEADLINE
    last_exc = None
    for attempt in range(EDGE_ATTEMPTS):
        remaining = deadline - time.monotonic()
        if remaining < 0.5:
            break
        timeout = min(EDGE_TIMEOUT, remaining)
        try:
            asyncio.run(_save(timeout))
            if os.path.getsize(tmp) > 1000:
                os.replace(tmp, path)
                with open(path, "rb") as f:
                    return f.read()
            last_exc = "empty audio"
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
        finally:
            try:
                if os.path.exists(tmp):
                    os.remove(tmp)
            except OSError:
                pass
        if attempt < EDGE_ATTEMPTS - 1:
            pause = min(0.3, max(0.0, deadline - time.monotonic() - 0.5))
            if pause:
                time.sleep(pause)
    if last_exc is not None:
        _last_error = "edge_tts: " + repr(last_exc)
    return None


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
        try:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass  # เบราว์เซอร์ปิดการเชื่อมต่อก่อน (เช่น เปลี่ยนข้อความเสียงใหม่)

    def _send_bytes(self, code, data, ctype, cache="public, max-age=86400", extra=None):
        try:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", cache)
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass  # เบราว์เซอร์ยกเลิกเสียงเดิมระหว่างโหลดเสียง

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
            # 1) Edge Neural TTS (เสียงธรรมชาติ) -> 2) Google Translate TTS (สำรอง)
            data = edge_tts_synth(text, lang)
            engine = "edge"
            if not data:
                data = google_tts(text, lang)
                engine = "google"
            if data:
                self._send_bytes(200, data, "audio/mpeg",
                                 extra={"X-TTS-Engine": engine, "X-TTS-Lang": lang})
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
                speak(clean_tts_text(text), lang)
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
