"""Tầng thiết bị: chụp màn hình và gửi cử chỉ tới LDPlayer qua ADB.

Mọi tọa độ ở đây tính theo KHUNG CHUẨN 1600x900. Nếu Android chạy ở độ phân
giải khác, ảnh được quy về khung chuẩn và tọa độ chạm được quy ngược lại.
"""

from __future__ import annotations

import gzip
import math
import os
import random
import struct
import re
import subprocess
import time
import zlib
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
import yaml

import sys

for _s in (sys.stdout, sys.stderr):  # console Windows mặc định không in được tiếng Việt
    try:
        _s.reconfigure(encoding="utf-8", line_buffering=True)
    except Exception:
        pass

REF_W, REF_H = 1600, 900
ROOT = Path(__file__).resolve().parent.parent

# Mã sự kiện Linux multi-touch (giao thức B)
EV_SYN, EV_KEY, EV_ABS = 0, 1, 3
BTN_TOUCH = 330
ABS_MT_SLOT, ABS_MT_X, ABS_MT_Y, ABS_MT_TRACKING_ID, ABS_MT_PRESSURE = 47, 53, 54, 57, 58


def _input_event_format(zygote: str) -> str:
    """Return the Linux input_event format for the primary Android ABI."""
    primary = zygote.strip().split("_")[0] if zygote.strip() else ""
    if primary == "zygote32":
        return "<iiHHi"
    if primary == "zygote64":
        return "<qqHHi"
    raise DeviceError(f"Unsupported Android zygote ABI: {zygote!r}")


def _pack_input_event(event: tuple, fmt: str) -> bytes:
    return struct.pack(fmt, 0, 0, event[0], event[1], event[2])


def load_config(path: str | os.PathLike | None = None) -> dict:
    path = Path(path) if path else ROOT / "config.yaml"
    with open(path, encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    cfg.setdefault("name", path.stem if path.stem != "config" else "main")
    return cfg


class DeviceError(RuntimeError):
    pass


def pid_alive(pid: int) -> bool:
    """Tiến trình còn chạy không. (Trên Windows không dùng os.kill(pid, 0): nó giết tiến trình.)"""
    if pid <= 0:
        return False
    if sys.platform == "win32":
        import ctypes
        h = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)   # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        code = ctypes.c_ulong()
        ok = ctypes.windll.kernel32.GetExitCodeProcess(h, ctypes.byref(code))
        ctypes.windll.kernel32.CloseHandle(h)
        return bool(ok) and code.value == 259                        # STILL_ACTIVE
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def lock_path(name: str) -> Path:
    return ROOT / "data" / "status" / f"{name}.pid"


def running_pid(name: str) -> int | None:
    """PID của bot đang chạy cho acc này, hoặc None."""
    try:
        pid = int(lock_path(name).read_text().strip())
    except (OSError, ValueError):
        return None
    return pid if pid_alive(pid) else None


def decode_raw_screencap(raw: bytes) -> np.ndarray | None:
    """Giải mã đầu ra `screencap` thô: header (w, h, format[, colorspace]) + RGBA."""
    if len(raw) < 16:
        return None
    w, h = struct.unpack_from("<II", raw, 0)
    header = len(raw) - w * h * 4
    if w == 0 or h == 0 or header not in (12, 16):
        return None
    rgba = np.frombuffer(raw, np.uint8, count=w * h * 4, offset=header).reshape(h, w, 4)
    return cv2.cvtColor(rgba, cv2.COLOR_RGBA2BGR)


@dataclass
class TouchInfo:
    path: str
    max_x: int
    max_y: int


class Device:
    def __init__(self, adb_path: str, serial: str):
        if not os.path.isfile(adb_path):
            raise DeviceError(f"Không thấy adb tại {adb_path}")
        self.adb = adb_path
        self.serial = serial
        self._check_connected()
        self.width, self.height = self._screen_size()
        if abs(self.width / self.height - REF_W / REF_H) > 0.01:
            raise DeviceError(f"Độ phân giải {self.width}x{self.height} không phải 16:9")
        self.touch = self._find_touch_device()
        self._tracking_id = random.randint(100, 900)
        self._event_format = _input_event_format(self.shell("getprop ro.zygote").strip())

    # ---------- ADB cơ bản ----------
    def _adb(self, *args: str, timeout: float = 15.0, binary: bool = False):
        res = subprocess.run(
            [self.adb, "-s", self.serial, *args],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout,
        )
        if res.returncode != 0:
            raise DeviceError(f"adb {' '.join(args)[:80]} lỗi: {res.stderr.decode(errors='replace')[:200]}")
        return res.stdout if binary else res.stdout.decode(errors="replace")

    def shell(self, cmd: str, timeout: float = 15.0) -> str:
        return self._adb("shell", cmd, timeout=timeout)

    def _check_connected(self):
        out = subprocess.run([self.adb, "devices"], capture_output=True, text=True, timeout=15).stdout
        if not re.search(rf"^{re.escape(self.serial)}\s+device\s*$", out, re.M):
            raise DeviceError(f"{self.serial} chưa kết nối. adb devices:\n{out}")

    def _screen_size(self) -> tuple[int, int]:
        m = re.search(r"(\d+)x(\d+)", self.shell("wm size"))
        if not m:
            raise DeviceError("Không đọc được wm size")
        w, h = int(m.group(1)), int(m.group(2))
        return (w, h) if w >= h else (h, w)

    def _find_touch_device(self) -> TouchInfo:
        """Dò thiết bị có ABS_MT_POSITION_X thay vì gắn cứng eventN."""
        out = self.shell("getevent -pl")
        for block in re.split(r"(?=add device)", out):
            path = re.search(r"add device \d+: (\S+)", block)
            mx = re.search(r"ABS_MT_POSITION_X.*?max (\d+)", block)
            my = re.search(r"ABS_MT_POSITION_Y.*?max (\d+)", block)
            if path and mx and my:
                return TouchInfo(path.group(1), int(mx.group(1)), int(my.group(1)))
        raise DeviceError("Không tìm thấy thiết bị cảm ứng đa điểm")

    def foreground_package(self) -> str:
        m = re.search(r"ResumedActivity.*? ([\w.]+)/", self.shell("dumpsys activity activities"))
        return m.group(1) if m else ""

    def force_stop(self, package: str):
        self.shell(f"am force-stop {package}")

    def launch(self, package: str):
        """Đưa app lên trước (không khởi động lại nếu đang chạy)."""
        act = self.shell(f"cmd package resolve-activity --brief {package}").strip().splitlines()[-1].strip()
        if "/" not in act:
            raise DeviceError(f"Không tìm thấy activity khởi chạy của {package}")
        self.shell(f"am start -n {act}")

    # ---------- Chụp ----------
    def capture(self) -> np.ndarray:
        """Trả ảnh BGR đã quy về khung chuẩn 1600x900."""
        last = None
        for _ in range(3):
            try:
                data = self._adb("exec-out", "screencap | gzip -1", timeout=10, binary=True)
                img = decode_raw_screencap(gzip.decompress(data))
                if img is not None:
                    if img.shape[0] > img.shape[1]:
                        img = cv2.rotate(img, cv2.ROTATE_90_COUNTERCLOCKWISE)
                    if img.shape[1] != REF_W or img.shape[0] != REF_H:
                        interp = cv2.INTER_CUBIC if img.shape[1] < REF_W else cv2.INTER_AREA
                        img = cv2.resize(img, (REF_W, REF_H), interpolation=interp)
                    return img
            except (DeviceError, subprocess.TimeoutExpired, EOFError, OSError, zlib.error) as e:
                last = e        # EOFError/zlib: adb trả dữ liệu cụt (giả lập đang bận) -> chụp lại
            time.sleep(0.3)
        raise DeviceError(f"Chụp màn hình thất bại: {last}")

    # ---------- Cử chỉ ----------
    def _to_touch(self, x: float, y: float) -> tuple[int, int]:
        tx = int(round(min(max(x, 0), REF_W - 1) * (self.touch.max_x + 1) / REF_W))
        ty = int(round(min(max(y, 0), REF_H - 1) * (self.touch.max_y + 1) / REF_H))
        return min(tx, self.touch.max_x), min(ty, self.touch.max_y)

    def _next_id(self) -> int:
        self._tracking_id = (self._tracking_id + 1) % 60000 + 1
        return self._tracking_id

    def _touch_pipe(self):
        """Kết nối giữ sẵn tới thiết bị cảm ứng: không tốn tiến trình cho mỗi sự kiện."""
        p = getattr(self, "_pipe", None)
        if p is None or p.poll() is not None:
            p = subprocess.Popen(
                [self.adb, "-s", self.serial, "exec-in", f"cat > {self.touch.path}"],
                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            self._pipe = p
            time.sleep(0.15)
        return p

    def _send(self, events: list, timeout: float = 20.0):
        """events: tuple (type, code, value) hoặc số nguyên micro-giây để ngủ.

        Mỗi nhóm sự kiện giữa hai lần ngủ được ghi một lần (struct input_event 64-bit, 24 byte).
        Nếu kết nối giữ sẵn hỏng thì quay về lệnh `sendevent` (chậm hơn nhiều).
        """
        try:
            pipe, buf = self._touch_pipe(), b""
            for e in events:
                if isinstance(e, int):
                    if buf:
                        pipe.stdin.write(buf)
                        pipe.stdin.flush()
                        buf = b""
                    time.sleep(e / 1e6)
                else:
                    buf += _pack_input_event(e, self._event_format)
            if buf:
                pipe.stdin.write(buf)
                pipe.stdin.flush()
            return
        except (OSError, ValueError):
            self._pipe = None
        dev = self.touch.path
        parts = [f"usleep {e}" if isinstance(e, int) else f"sendevent {dev} {e[0]} {e[1]} {e[2]}" for e in events]
        self.shell(";".join(parts), timeout=timeout)

    def tap(self, x: float, y: float):
        tx, ty = self._to_touch(x + random.uniform(-2, 2), y + random.uniform(-2, 2))
        self._send([
            (EV_ABS, ABS_MT_SLOT, 0), (EV_ABS, ABS_MT_TRACKING_ID, self._next_id()),
            (EV_ABS, ABS_MT_X, tx), (EV_ABS, ABS_MT_Y, ty), (EV_ABS, ABS_MT_PRESSURE, 1),
            (EV_KEY, BTN_TOUCH, 1), (EV_SYN, 0, 0),
            random.randint(50000, 90000),
            (EV_ABS, ABS_MT_TRACKING_ID, -1), (EV_KEY, BTN_TOUCH, 0), (EV_SYN, 0, 0),
        ])

    @staticmethod
    def _human_path(distance: float):
        """Độ lệch ngang (px) theo t in [0,1] cho một lần vuốt; luôn bằng 0 ở hai đầu.

        Ngón tay vuốt bản đồ gần như đi thẳng: phần lớn lần vuốt chỉ lệch 0-3 px, một số lần
        có một cung rất nhẹ (một chiều, không đổi dấu giữa đường nên không thành hình con rắn),
        cộng rung tay cực nhỏ. Sự khác nhau giữa các lần nằm ở tốc độ, thời lượng, điểm bắt đầu
        và hướng vuốt chứ không phải ở độ cong.
        """
        bowed = random.random() < 0.4
        amp = min(22.0, distance * random.uniform(0.008, 0.025)) if bowed else random.uniform(0.0, 3.0)
        sign = random.choice((-1, 1))
        skew = random.uniform(0.8, 1.25)             # đỉnh cung lệch nhẹ về đầu hoặc cuối
        tremor = random.uniform(0.15, 0.45)

        def fn(t: float) -> float:
            env = math.sin(math.pi * t)
            return sign * amp * math.sin(math.pi * (t ** skew)) + random.gauss(0, tremor) * env
        return fn

    def swipe(self, x1: float, y1: float, x2: float, y2: float, steps: int = 10, hold_ms: int = 120,
              _no_split: bool = False):
        """Pan map with a varied, human-like finger path and a settled release."""
        dx, dy = x2 - x1, y2 - y1
        distance = (dx * dx + dy * dy) ** 0.5
        if distance > 650 and not _no_split and random.random() < 0.3:
            # Người thật hay vuốt một đoạn dài thành hai lần: nhấc tay, nghỉ chút, vuốt tiếp.
            r = random.uniform(0.5, 0.7)
            self.swipe(x1, y1, x1 + dx * r, y1 + dy * r, _no_split=True)
            time.sleep(random.uniform(0.12, 0.45))
            sx, sy = x1 + random.uniform(-25, 25), y1 + random.uniform(-15, 15)
            self.swipe(sx, sy, sx + dx * (1 - r), sy + dy * (1 - r), _no_split=True)
            return
        if distance > 80:
            duration_ms = max(420, min(1050, 430 + distance * 0.43 + random.uniform(-110, 110)))
            steps = max(20, min(48, round(duration_ms / 21)))
            start_hold_ms = random.randint(45, 130)
            release_hold_ms = max(80, min(190, hold_ms + random.randint(-40, 70)))
            self._single_finger_drag(
                x1, y1, x2, y2, steps=steps, start_hold_ms=start_hold_ms,
                hold_ms=release_hold_ms, duration_ms=duration_ms,
                easing=random.choices(("smooth", "ease_out", "ease_in"), weights=(40, 45, 15))[0],
                timing_jitter=random.uniform(0.2, 0.45), path_fn=self._human_path(distance),
            )
            return
        # Short pans: still a visible, eased motion (a 0.15 s flick looks mechanical).
        duration_ms = random.uniform(240, 400) + distance * 1.2
        self._single_finger_drag(
            x1, y1, x2, y2, steps=max(14, round(duration_ms / 20)),
            start_hold_ms=random.randint(35, 90), hold_ms=max(60, hold_ms + random.randint(-40, 60)),
            duration_ms=duration_ms, easing="smooth", timing_jitter=0.2,
            path_fn=self._human_path(max(distance, 20.0) * 0.5),
        )

    def drag_portrait(self, x1: float, y1: float, x2: float, y2: float):
        """Giữ chân dung trước khi kéo để game có thời gian chọn đạo quân.

        Kéo chậm theo cung nhẹ, tốc độ lúc nhanh lúc chậm, rồi dừng lại ở đích một chút
        trước khi thả (như người thật nhắm vào mỏ); đích lệch vài pixel cho mỗi lần.
        """
        distance = ((x2 - x1) ** 2 + (y2 - y1) ** 2) ** 0.5
        duration_ms = max(750, min(1600, 560 + distance * 0.6 + random.uniform(-130, 130)))
        max_curve = min(45.0, distance * 0.06)
        self._single_finger_drag(
            x1, y1, x2 + random.uniform(-3, 3), y2 + random.uniform(-3, 3),
            steps=max(30, round(duration_ms / 20)), start_hold_ms=random.randint(380, 560),
            hold_ms=random.randint(200, 420), duration_ms=duration_ms,
            curve_px=random.choice((-1, 1)) * random.uniform(max_curve * 0.4, max(max_curve, 1.0)),
            easing="smooth", timing_jitter=0.3,
        )

    def _single_finger_drag(self, x1: float, y1: float, x2: float, y2: float, *,
                            steps: int, start_hold_ms: int, hold_ms: int, slow_start: bool = False,
                            duration_ms: float | None = None, curve_px: float = 0.0,
                            easing: str = "ease_out", timing_jitter: float = 0.0, path_fn=None):
        ev: list = [(EV_ABS, ABS_MT_SLOT, 0), (EV_ABS, ABS_MT_TRACKING_ID, self._next_id())]
        sx, sy = self._to_touch(x1, y1)
        ev += [(EV_ABS, ABS_MT_X, sx), (EV_ABS, ABS_MT_Y, sy), (EV_ABS, ABS_MT_PRESSURE, 1),
               (EV_KEY, BTN_TOUCH, 1), (EV_SYN, 0, 0), start_hold_ms * 1000]
        total_us = (duration_ms or steps * 12) * 1000
        if timing_jitter:
            weights = [random.uniform(1 - timing_jitter, 1 + timing_jitter) for _ in range(steps)]
            intervals = [max(8000, round(total_us * weight / sum(weights))) for weight in weights]
        else:
            intervals = [max(8000, round(total_us / steps))] * steps
        for i in range(1, steps + 1):
            raw_t = i / steps
            if easing == "smooth" or slow_start:
                t = raw_t * raw_t * (3 - 2 * raw_t)
            elif easing == "ease_in":
                t = raw_t * raw_t
            else:
                t = 1 - (1 - raw_t) ** 2
            # A small, single arc across the gesture avoids a perfectly rigid
            # ruler-straight path; it returns to the requested endpoint exactly.
            arc = path_fn(t) if path_fn is not None else curve_px * 4 * t * (1 - t)
            length = max(1.0, ((x2 - x1) ** 2 + (y2 - y1) ** 2) ** 0.5)
            px_screen = x1 + (x2 - x1) * t - (y2 - y1) / length * arc
            py_screen = y1 + (y2 - y1) * t + (x2 - x1) / length * arc
            px, py = self._to_touch(px_screen, py_screen)
            ev += [(EV_ABS, ABS_MT_X, px), (EV_ABS, ABS_MT_Y, py),
                   (EV_SYN, 0, 0), intervals[i - 1]]
        ev += [hold_ms * 1000, (EV_ABS, ABS_MT_TRACKING_ID, -1), (EV_KEY, BTN_TOUCH, 0), (EV_SYN, 0, 0)]
        self._send(ev)

    def pinch(self, zoom_out: bool, amount: float = 120, steps: int = 10,
              cx: float = REF_W / 2, cy: float = REF_H / 2):
        """Chụm hai ngón. amount = số pixel (khung chuẩn) mỗi ngón di chuyển."""
        near, far = 110.0, 110.0 + amount
        r0, r1 = (far, near) if zoom_out else (near, far)
        ux, uy = 0.88, 0.48  # hướng chéo của hai ngón

        def pts(r):
            return self._to_touch(cx - r * ux, cy - r * uy), self._to_touch(cx + r * ux, cy + r * uy)

        a, b = pts(r0)
        ev: list = [
            (EV_ABS, ABS_MT_SLOT, 0), (EV_ABS, ABS_MT_TRACKING_ID, self._next_id()),
            (EV_ABS, ABS_MT_X, a[0]), (EV_ABS, ABS_MT_Y, a[1]), (EV_ABS, ABS_MT_PRESSURE, 1),
            (EV_KEY, BTN_TOUCH, 1),
            (EV_ABS, ABS_MT_SLOT, 1), (EV_ABS, ABS_MT_TRACKING_ID, self._next_id()),
            (EV_ABS, ABS_MT_X, b[0]), (EV_ABS, ABS_MT_Y, b[1]), (EV_ABS, ABS_MT_PRESSURE, 1),
            (EV_SYN, 0, 0), 25000,
        ]
        for i in range(1, steps + 1):
            a, b = pts(r0 + (r1 - r0) * i / steps)
            ev += [(EV_ABS, ABS_MT_SLOT, 0), (EV_ABS, ABS_MT_X, a[0]), (EV_ABS, ABS_MT_Y, a[1]),
                   (EV_ABS, ABS_MT_SLOT, 1), (EV_ABS, ABS_MT_X, b[0]), (EV_ABS, ABS_MT_Y, b[1]),
                   (EV_SYN, 0, 0), 15000]
        ev += [60000,
               (EV_ABS, ABS_MT_SLOT, 0), (EV_ABS, ABS_MT_TRACKING_ID, -1),
               (EV_ABS, ABS_MT_SLOT, 1), (EV_ABS, ABS_MT_TRACKING_ID, -1),
               (EV_KEY, BTN_TOUCH, 0), (EV_SYN, 0, 0)]
        self._send(ev)


def resolve_adb(configured: str | None = None) -> str:
    """Tìm adb.exe: biến môi trường ADB_PATH > đường dẫn trong config (nếu tồn tại)
    > tự dò LDPlayer14 trên các ổ đĩa > adb trong PATH. Nhờ vậy mỗi máy dev có
    thể đặt ổ đĩa khác nhau mà không phải sửa config.yaml dùng chung."""
    candidates = [os.environ.get("ADB_PATH"), configured]
    for drive in "CDEFGH":
        for sub in ("LDPlayer14", "LDPlayer"):
            candidates.append(rf"{drive}:\LDPlayer\{sub}\adb.exe")
    for path in candidates:
        if path and os.path.isfile(path):
            return path
    import shutil
    return shutil.which("adb") or configured or "adb"


def open_device(cfg: dict | None = None) -> Device:
    cfg = cfg or load_config()
    return Device(resolve_adb(cfg.get("adb_path")), cfg["serial"])
