"""Giao diện web chỉ huy bot nhồi lính thủ cờ.

    .venv\\Scripts\\python dashboard.py            # mở http://127.0.0.1:8770
    .venv\\Scripts\\python dashboard.py --port 9000 --config configs\\acc2.yaml

Trên giao diện: lưu công trình (cờ / đèo / pháo đài), chọn công trình để nhồi, dừng, gọi quân về,
kiểm tra công trình, chỉnh số đạo / TỐI ĐA / Chọn Nhiều, xem màn hình game và log trực tiếp.
Chỉ một việc chạy một lúc; mọi việc dừng được bằng nút Dừng.
"""

from __future__ import annotations

import argparse
import json
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import cv2

from defbot import targets as store
from defbot.bot import DefBot, Stop
from defbot.device import ROOT, load_config

SETTINGS_PATH = ROOT / "data" / "ui_settings.json"
SETTING_KEYS = {"max_marches": int, "multi_select": bool, "fill_max": bool, "use_field_armies": bool,
                "wait_when_full": int, "wait_when_queue_full": int, "lost_after_misses": int}
PAGE = (Path(__file__).resolve().parent / "defbot" / "ui.html")


class Controller:
    def __init__(self, cfg_path: str | None):
        self.cfg_path = cfg_path
        self.bot: DefBot | None = None
        self.error = ""
        self.job: str | None = None          # "nhoi" | "recall" | "inspect" | "add_here"
        self.job_target: str | None = None
        self.thread: threading.Thread | None = None
        self.lock = threading.Lock()
        self.cap_lock = threading.Lock()
        self.frame = None
        self.frame_time = 0.0
        self.connect()

    # ---------- cài đặt ----------
    def settings(self) -> dict:
        cfg = load_config(self.cfg_path)
        base = {k: cfg.get(k) for k in SETTING_KEYS}
        try:
            base.update(json.loads(SETTINGS_PATH.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            pass
        base["max_marches"] = base.get("max_marches") or 0
        return base

    def save_settings(self, data: dict):
        cur = self.settings()
        for k, conv in SETTING_KEYS.items():
            if k in data:
                cur[k] = conv(data[k])
        SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
        SETTINGS_PATH.write_text(json.dumps(cur, ensure_ascii=False, indent=2), encoding="utf-8")
        if self.bot:
            self.bot.cfg.update(cur)

    # ---------- kết nối giả lập ----------
    def connect(self):
        try:
            cfg = load_config(self.cfg_path)
            cfg.update(self.settings())
            self.bot = DefBot(cfg)
            self.bot.keep_lock = True
            real = self.bot.dev.capture

            def capture():
                with self.cap_lock:
                    f = real()
                self.frame, self.frame_time = f, time.time()
                return f
            self.bot.dev.capture = capture
            self.error = ""
            self.bot.log("Giao diện đã kết nối giả lập")
        except BaseException as e:  # noqa: BLE001 - hiện lỗi lên giao diện thay vì chết
            self.bot = None
            self.error = f"Không kết nối được giả lập: {e}"

    def screenshot(self) -> bytes | None:
        if self.bot is None:
            return None
        if self.job is None and time.time() - self.frame_time > 1.5:
            try:
                self.bot.dev.capture()
            except Exception:  # noqa: BLE001
                pass
        if self.frame is None:
            return None
        small = cv2.resize(self.frame, (800, 450), interpolation=cv2.INTER_AREA)
        ok, buf = cv2.imencode(".jpg", small, [cv2.IMWRITE_JPEG_QUALITY, 75])
        return buf.tobytes() if ok else None

    # ---------- việc nền ----------
    def start_job(self, kind: str, tid: str | None, fn):
        with self.lock:
            if self.bot is None:
                raise RuntimeError(self.error or "chưa kết nối giả lập")
            if self.thread and self.thread.is_alive():
                raise RuntimeError(f"bot đang bận ({self.job}); bấm Dừng trước")
            self.bot.stop_event.clear()
            self.job, self.job_target = kind, tid

            def wrap():
                b = self.bot
                try:
                    fn(b)
                except Stop as e:
                    b.log(f"Dừng: {e}")
                except Exception as e:  # noqa: BLE001
                    b.log(f"Lỗi: {e}")
                    traceback.print_exc()
                finally:
                    b.state = "rảnh"
                    self.job = self.job_target = None
            self.thread = threading.Thread(target=wrap, daemon=True)
            self.thread.start()

    def _use_target(self, b: DefBot, tid: str) -> dict:
        t = store.get(tid)
        if not t:
            raise RuntimeError("không có công trình này")
        b.target, b.target_id = (t["x"], t["y"]), t["id"]
        b.cfg.update(self.settings())
        b._miss = 0
        return t

    def nhoi(self, tid: str):
        t = store.get(tid)
        if t and t.get("lost"):
            raise RuntimeError("công trình này đang đánh dấu MẤT; bấm 'Đặt lại' nếu nó vẫn còn")

        def fn(b):
            t = self._use_target(b, tid)
            b.state = f"nhồi lính vào {t['name']}"
            store.update(tid, status="đang nhồi")
            b.run()
            cur = store.get(tid)
            if cur and not cur.get("lost"):
                store.update(tid, status="đã dừng nhồi")
        self.start_job("nhoi", tid, fn)

    def recall(self, tid: str):
        def fn(b):
            t = self._use_target(b, tid)
            b.state = f"gọi quân về từ {t['name']}"
            n = b.recall_all()
            store.update(tid, status=f"đã gọi về {n} đạo")
        self.start_job("recall", tid, fn)

    def inspect(self, tid: str):
        def fn(b):
            t = self._use_target(b, tid)
            b.state = f"kiểm tra {t['name']}"
            b.inspect()
        self.start_job("inspect", tid, fn)

    def add_here(self, name: str):
        def fn(b):
            b.state = "đọc công trình giữa màn hình"
            st = b.hud.read(b.dev.capture())
            if not st.has_coords:
                raise RuntimeError("không đọc được tọa độ: mở bản đồ thế giới, để công trình ở giữa màn hình")
            t = store.add(name, st.x, st.y)
            b.log(f"Đã lưu {t['name']} tại {st.x},{st.y}; kiểm tra công trình")
            b.target, b.target_id = (st.x, st.y), t["id"]
            info = b.inspect()
            if not name and info.get("kind"):
                store.update(t["id"], name=f"{store.KIND_VI[info['kind']]} {st.x},{st.y}")
        self.start_job("add_here", None, fn)

    def stop(self):
        if self.bot:
            self.bot.stop_event.set()

    def status(self) -> dict:
        b = self.bot
        return {
            "connected": b is not None, "error": self.error,
            "job": self.job, "job_target": self.job_target,
            "state": b.state if b else "",
            "stats": b.stats if b else {},
            "last_info": b.last_info if b else {},
            "log": list(b.log_lines)[-120:] if b else [],
            "targets": store.load(), "settings": self.settings(), "kinds": store.KIND_VI,
        }


def make_handler(ctl: Controller):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code: int, body: bytes, ctype: str):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj, code=200):
            self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

        def do_GET(self):
            path = self.path.split("?")[0]
            if path == "/":
                self._send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
            elif path == "/api/status":
                self._json(ctl.status())
            elif path == "/shot.jpg":
                img = ctl.screenshot()
                if img:
                    self._send(200, img, "image/jpeg")
                else:
                    self._send(404, b"", "text/plain")
            else:
                self._send(404, b"not found", "text/plain")

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            try:
                data = json.loads(self.rfile.read(n) or b"{}")
            except ValueError:
                data = {}
            path = self.path.split("?")[0]
            try:
                if path == "/api/start":
                    ctl.nhoi(data["id"])
                elif path == "/api/stop":
                    ctl.stop()
                elif path == "/api/recall":
                    ctl.recall(data["id"])
                elif path == "/api/inspect":
                    ctl.inspect(data["id"])
                elif path == "/api/targets/add":
                    x, y = int(data["x"]), int(data["y"])
                    if not (0 <= x <= 1200 and 0 <= y <= 1200):
                        raise RuntimeError("tọa độ phải trong khoảng 0-1200")
                    store.add(data.get("name", "").strip(), x, y)
                elif path == "/api/targets/add_here":
                    ctl.add_here(data.get("name", "").strip())
                elif path == "/api/targets/delete":
                    if ctl.job_target == data["id"]:
                        raise RuntimeError("đang chạy trên công trình này; dừng trước")
                    store.remove(data["id"])
                elif path == "/api/targets/rename":
                    store.update(data["id"], name=data["name"].strip())
                elif path == "/api/targets/reset":
                    store.update(data["id"], lost=False, status="đã đặt lại")
                elif path == "/api/settings":
                    ctl.save_settings(data)
                elif path == "/api/reconnect":
                    if ctl.bot is None:
                        ctl.connect()
                else:
                    return self._json({"ok": False, "error": "không có lệnh này"}, 404)
                self._json({"ok": True})
            except (RuntimeError, KeyError, ValueError) as e:
                self._json({"ok": False, "error": str(e)}, 400)

    return H


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8770)
    ap.add_argument("--config")
    args = ap.parse_args()
    ctl = Controller(args.config)
    srv = ThreadingHTTPServer((args.host, args.port), make_handler(ctl))
    print(f"Giao diện: http://{args.host}:{args.port}  (Ctrl+C để tắt)", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        ctl.stop()
