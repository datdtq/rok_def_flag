"""Bot nhồi lính thủ cờ (cứu viện cờ / pháo đài / đèo liên minh) trong Rise of Kingdoms.

Quy trình giống cách người chơi "nhồi lính" trong video hướng dẫn:

    1. Đưa camera tới công trình (ô tìm tọa độ của game: #, X, Y, kính lúp).
    2. Chạm vào công trình (cờ ở giữa màn hình; với đèo/pháo đài lớn thì chạm nhiều điểm
       quanh tâm, giống mẹo "kéo vào tường của đèo" cho dễ trúng).
    3. CỨU VIỆN -> đọc "Sức Chứa Cứu Viện: a/b" -> "Chạm để gia nhập".
    4. Bảng hàng đợi "Hàng đợi k/N":
         - (tùy chọn) kéo đạo đang về / đang đứng chờ ngoài bản đồ vào cờ;
         - Quân Mới -> TỐI ĐA (đạo mang đủ sức chứa) -> HÀNH QUÂN; hoặc bật "Chọn Nhiều"
           để mọi ô hành quân trống ra cờ trong một lần bấm.
    5. Chờ một lúc rồi lặp lại: đạo nào chết / bị đánh văng về thì ô trống lại được nhồi tiếp.

Bot chỉ bấm: kính lúp tìm tọa độ, công trình, CỨU VIỆN, Chạm để gia nhập, Quân Mới,
Chọn Nhiều, ô đội hình lưu sẵn, HÀNH QUÂN, nút X của các bảng. Không dùng phím Back
(ở bản đồ nó mở hộp thoại thoát game), không bấm gems / tăng tốc.
"""

from __future__ import annotations

import os
import re
import threading
import time
from collections import deque
from pathlib import Path

import cv2

from .device import ROOT, lock_path, open_device, running_pid
from .hud import HudReader, find_badges
from . import targets as store
from .text import norm, parse_int

# ---- tọa độ đã đo trên LDPlayer 1600x900 (khung chuẩn) ----
CITY_BTN = (72, 842)                 # nút thành <-> bản đồ
SEARCH_BTN = (551, 25)               # kính lúp cạnh tọa độ (HUD đầy đủ)
SEARCH_X_FIELD = (800, 180)
SEARCH_Y_FIELD = (980, 180)
SEARCH_GO = (1106, 178)
IME_OK = (1518, 848)                 # nút OK của ô nhập chữ LDPlayer
DIALOG_CLOSE = (1395, 55)            # X của bảng CỨU VIỆN / Quân Mới
MULTI_BOX = (1384, 764)              # ô vuông "Chọn Nhiều" khi đang TẮT
MULTI_BOX_ON = (1243, 764)           # khi BẬT, màn Quân Mới dịch sang trái -> ô vuông ở đây
MULTI_CLOSE = (1255, 55)             # X của màn Quân Mới khi đang Chọn Nhiều
PRESET_BTNS = {1: (1380, 291), 2: (1380, 359), 3: (1380, 427), 4: (1380, 495),
               5: (1380, 563), 6: (1380, 632), 7: (1380, 700)}
SELECT_BADGES = (1548, 130, 890)     # cột huy hiệu các đạo trong bảng "Hàng đợi k/N"
CARD_REGION = (1120, 150, 1410, 900)

# Vùng tìm nút / dòng chữ cố định (x1, y1, x2, y2)
PANEL_REGION = (100, 150, 1500, 800)     # panel công trình trên bản đồ (hiện bên trái hoặc phải)
DIALOG_REGION = (160, 100, 1440, 880)    # bảng CỨU VIỆN
QUEUE_REGION = (1000, 0, 1600, 330)      # bảng "Hàng đợi k/N" (nút Quân Mới)
MARCH_REGION = (560, 700, 1500, 870)     # hàng nút dưới của màn Quân Mới
MAX_REGION = (560, 730, 1220, 860)
CAPACITY_LINE = (600, 238, 1190, 274)    # "Sức Chứa Cứu Viện: a/b"
STATUS_LINE = (440, 182, 900, 218)       # "Độ bền: 100% Tình trạng: Khá"
TITLE_LINE = (440, 138, 900, 178)        # tên công trình trong bảng CỨU VIỆN (cùng độ lệch với dòng sức chứa)
QUEUE_LINE = (1440, 12, 1600, 50)        # "Hàng đợi k/N"
TROOPS_LINE = (760, 618, 1000, 650)      # "Đội quân: a/b" (gửi 1 đạo)
TROOPS_LINE_MULTI = (620, 618, 860, 650)  # (Chọn Nhiều: màn dịch trái)

BUTTONS = {k: cv2.imread(str(Path(__file__).resolve().parent / "assets" / "buttons" / f"{k}.png"))
           for k in ("cuuvien", "gianhap", "quanmoi", "toida", "hanhquan", "recall", "confirm_yes")}
GARRISON_REGION = (1180, 480, 1420, 870)  # cột nút gọi về (mũi tên vàng) của các đạo mình trong bảng CỨU VIỆN

# Điểm chạm quanh tâm màn hình (sau khi tìm tọa độ, công trình nằm giữa màn hình).
DEFAULT_TAP_POINTS = [(800, 450), (800, 400), (800, 500), (740, 440), (860, 440), (800, 350)]


class Stop(Exception):
    pass


class DefBot:
    def __init__(self, cfg: dict, dry_run: bool = False):
        self.cfg = cfg
        self.dry_run = dry_run
        self.name = cfg.get("name", "main")
        other = running_pid(self.name)
        if other and other != os.getpid():
            raise SystemExit(f"Acc '{self.name}' đang có một bot khác chạy (PID {other}).")
        self.dev = open_device(cfg)
        self.hud = HudReader()
        lock_path(self.name).parent.mkdir(parents=True, exist_ok=True)
        lock_path(self.name).write_text(str(os.getpid()))
        self.stop_files = [ROOT / "STOP", ROOT / f"STOP_{self.name}"]
        self.run_dir = ROOT / "runs" / f"{time.strftime('%Y%m%d_%H%M%S')}_{self.name}"
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self._log = open(self.run_dir / "log.txt", "a", encoding="utf-8")
        self._shot = 0
        self._preset_i = 0
        self._cap_dy = 0
        self.target: tuple[int, int] | None = None
        self.target_id: str | None = None      # công trình đã lưu (data/targets.json) đang nhồi
        self.stop_event = threading.Event()     # giao diện web dừng bot bằng cờ này
        self.log_lines: deque[str] = deque(maxlen=400)
        self.state = "rảnh"
        self.last_info: dict = {}
        self._miss = 0
        self.stats = {"cycles": 0, "sent_marches": 0, "full": 0, "queue_full": 0, "errors": 0}

    # ---------- tiện ích ----------
    def log(self, msg: str):
        line = f"[{time.strftime('%H:%M:%S')}] {msg}"
        print(line, flush=True)
        self.log_lines.append(line)
        self._log.write(line + "\n")
        self._log.flush()

    def save(self, frame, tag: str):
        self._shot += 1
        cv2.imwrite(str(self.run_dir / f"{self._shot:04d}_{tag}.jpg"), frame, [cv2.IMWRITE_JPEG_QUALITY, 85])

    def check_stop(self):
        if self.stop_event.is_set():
            raise Stop("lệnh dừng từ giao diện")
        if any(f.exists() for f in self.stop_files):
            raise Stop("thấy file STOP")

    def sleep(self, seconds: float):
        """Ngủ nhưng vẫn phản hồi file STOP."""
        end = time.time() + seconds
        while time.time() < end:
            self.check_stop()
            time.sleep(min(1.0, max(0.0, end - time.time())))

    def texts(self, frame, x1, y1, x2, y2):
        """OCR một vùng; trả [(cx, cy, chữ đã chuẩn hóa)] theo khung chuẩn."""
        res, _ = self.hud.ocr(frame[y1:y2, x1:x2])
        return [(int(sum(p[0] for p in box) / 4) + x1, int(sum(p[1] for p in box) / 4) + y1, norm(text))
                for box, text, _ in (res or [])]

    def wait_text(self, pred, region, timeout: float = 5.0):
        """Chờ tới khi có chữ thỏa `pred(chữ)` trong vùng. Trả (frame, (x, y) | None, mọi chữ)."""
        end = time.time() + timeout
        while True:
            frame = self.dev.capture()
            rows = self.texts(frame, *region)
            for cx, cy, t in rows:
                if pred(t):
                    return frame, (cx, cy), rows
            if time.time() > end:
                return frame, None, rows
            time.sleep(0.4)

    def type_text(self, text: str):
        """Gõ chữ vào ô đang chọn (xóa nội dung cũ trước)."""
        self.dev.shell("input keyevent 123")                       # MOVE_END
        self.dev.shell("input keyevent " + " ".join(["67"] * 6))   # DEL x6
        self.dev.shell(f"input text {text}")

    # ---------- màn hình / phục hồi ----------
    def dialog_title(self, frame) -> str:
        return " ".join(t for _, _, t in self.texts(frame, 560, 20, 1040, 90))

    def on_select_screen(self, frame) -> bool:
        if any("hangdoi" in t for _, _, t in self.texts(frame, 1380, 0, 1600, 110)):
            return True
        return any(t == "quanmoi" for _, _, t in self.texts(frame, 1100, 120, 1420, 240))

    def leave_select(self):
        """Thoát bảng "Hàng đợi k/N": chạm vào đất trống."""
        for spot in ((500, 780), (300, 600), (700, 820)):
            self.dev.tap(*spot)
            time.sleep(1.2)
            if self.hud.read(self.dev.capture()).screen == "world_map":
                return

    def close_map_panel(self):
        """Đóng panel công trình bằng một cú kéo rất ngắn trên bản đồ (không dùng Back)."""
        self.dev.swipe(1350, 760, 1400, 780)
        time.sleep(0.8)

    def recover(self) -> bool:
        """Đưa về bản đồ thế giới, không còn bảng nào mở. Trả True nếu về được."""
        for _ in range(5):
            self.check_stop()
            frame = self.dev.capture()
            st = self.hud.read(frame)
            title = self.dialog_title(frame)
            if "cuuvien" in title or "quanmoi" in title:
                self.close_dialog()
                continue
            if self.on_select_screen(frame):
                self.leave_select()
                continue
            if any("thoat" in t for _, _, t in self.texts(frame, 500, 380, 1100, 450)):
                self.log("   phục hồi: hộp thoại thoát game -> HỦY")
                self.dev.tap(965, 596)
                time.sleep(1.0)
                continue
            if st.screen == "city":
                self.dev.tap(*CITY_BTN)
                time.sleep(2.5)
                continue
            if st.screen == "world_map":
                if self.find_reinforce_button(frame):
                    self.close_map_panel()
                    continue
                return True
            time.sleep(1.5)
        return self.hud.read(self.dev.capture()).screen == "world_map"

    def ensure_expanded_map(self):
        """Bản đồ thế giới với HUD đầy đủ (zoom mặc định): vào thành rồi ra lại nếu cần."""
        st = self.hud.read(self.dev.capture())
        if st.screen == "world_map" and st.hud == "expanded" and st.has_coords:
            return st
        if st.screen == "world_map":
            self.dev.tap(*CITY_BTN)
            time.sleep(3.0)
        self.dev.tap(*CITY_BTN)
        time.sleep(3.0)
        return self.hud.read(self.dev.capture())

    # ---------- tới công trình ----------
    def goto(self, x: int, y: int) -> bool:
        st = self.hud.read(self.dev.capture())
        if st.screen == "world_map" and st.has_coords and st.hud == "expanded" \
                and abs(st.x - x) <= 1 and abs(st.y - y) <= 1:
            return True
        for attempt in range(3):
            self.check_stop()
            st = self.ensure_expanded_map()
            if st.screen != "world_map" or st.hud != "expanded":
                self.log(f"   chưa về được bản đồ (màn hình={st.screen}, hud={st.hud}); thử lại")
                self.recover()
                continue
            self.dev.tap(*SEARCH_BTN)
            time.sleep(1.2)
            self.dev.tap(*SEARCH_X_FIELD)
            time.sleep(0.8)
            self.type_text(str(x))
            time.sleep(0.4)
            self.dev.tap(*IME_OK)
            time.sleep(0.7)
            self.dev.tap(*SEARCH_Y_FIELD)
            time.sleep(0.8)
            self.type_text(str(y))
            time.sleep(0.4)
            self.dev.tap(*IME_OK)
            time.sleep(0.7)
            self.dev.tap(*SEARCH_GO)
            time.sleep(2.5)
            st = self.hud.read(self.dev.capture())
            if st.has_coords and abs(st.x - x) <= 1 and abs(st.y - y) <= 1:
                return True
            self.log(f"   tìm tọa độ lần {attempt + 1}: camera ở {st.x},{st.y}, cần {x},{y}")
            self.save(self.dev.capture(), "goto_miss")
            self.recover()
        return False

    # ---------- nhận diện nhanh: mẫu ảnh nút + đọc chữ một dòng ----------
    def find_btn(self, frame, key: str, region=None, thr: float = 0.85):
        """Tâm nút `key` (mẫu trong assets/buttons) trên khung hình, hoặc None. Mất vài ms."""
        x1, y1, x2, y2 = region or (0, 0, 1600, 900)
        tpl = BUTTONS[key]
        res = cv2.matchTemplate(frame[y1:y2, x1:x2], tpl, cv2.TM_CCOEFF_NORMED)
        _, score, _, loc = cv2.minMaxLoc(res)
        if score < thr:
            return None
        return x1 + loc[0] + tpl.shape[1] // 2, y1 + loc[1] + tpl.shape[0] // 2

    def wait_btn(self, key: str, region=None, timeout: float = 3.0):
        """Chụp liên tục tới khi thấy nút. Trả (frame, (x, y) | None)."""
        end = time.time() + timeout
        while True:
            frame = self.dev.capture()
            pos = self.find_btn(frame, key, region)
            if pos or time.time() > end:
                return frame, pos

    def line_text(self, frame, x1, y1, x2, y2, scale: float = 1.0) -> str:
        """Đọc MỘT dòng chữ trong vùng cắt cố định (bỏ bước dò chữ: ~20-60 ms thay vì ~1 s)."""
        img = frame[y1:y2, x1:x2]
        if scale != 1.0:
            img = cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        res, _ = self.hud.ocr(img, use_det=False, use_cls=False)
        return norm(" ".join(str(r[0]) for r in (res or [])))

    # ---------- panel công trình ----------
    def find_reinforce_button(self, frame):
        """Panel công trình đang mở -> (vị trí nút CỨU VIỆN, ""), không thì None."""
        pos = self.find_btn(frame, "cuuvien", PANEL_REGION)
        return (pos, "") if pos else None

    def open_structure_panel(self):
        points = [tuple(p) for p in (self.cfg.get("tap_points") or DEFAULT_TAP_POINTS)]
        for px, py in points:
            self.check_stop()
            self.dev.tap(px, py)
            frame, pos = self.wait_btn("cuuvien", PANEL_REGION, timeout=1.6)
            if pos:
                return pos, ""
            rows = [t for _, _, t in self.texts(frame, 100, 150, 1500, 800)]
            if any(t in ("tancong", "dotkich", "tieuthu") for t in rows):
                self.save(frame, "not_ours")
                self.close_map_panel()
                self.mark_lost("công trình ở đây không còn của liên minh (panel có nút tấn công)")
            st = self.hud.read(frame)
            if st.screen != "world_map" or (st.has_coords and self.target
                                           and (abs(st.x - self.target[0]) > 2 or abs(st.y - self.target[1]) > 2)):
                # chạm trúng thứ khác làm camera trôi / mở màn khác: quay lại rồi thử điểm kế
                self.recover()
                if self.target:
                    self.goto(*self.target)
            elif rows:
                self.close_map_panel()
        self.save(self.dev.capture(), "no_reinforce_btn")
        return None

    def read_capacity(self, frame):
        """(đang có, tối đa) của "Sức Chứa Cứu Viện" và tên công trình, hoặc (None, "").
        Khi cờ đã có quân, nội dung bảng dịch xuống: thử vài độ lệch dọc, ưu tiên độ lệch lần trước."""
        x1, y1, x2, y2 = CAPACITY_LINE
        offsets = [self._cap_dy] + [d for d in (0, 30, 60, 90, -30) if d != self._cap_dy]
        for dy in offsets:
            t = self.line_text(frame, x1, y1 + dy, x2, y2 + dy)
            # OCR hay đọc số 0 thành chữ o: "0/1.50o.000"
            m = re.search(r"cuuvien[:;.]?([\do.,]+)/([\do.,]+)", t)
            if m:
                a, b = parse_int(m.group(1).replace("o", "0")), parse_int(m.group(2).replace("o", "0"))
                if a is not None and b:
                    self._cap_dy = dy
                    tx1, ty1, tx2, ty2 = TITLE_LINE
                    title = self.line_text(frame, tx1, ty1 + dy, tx2, ty2 + dy)
                    sx1, sy1, sx2, sy2 = STATUS_LINE
                    status = self.line_text(frame, sx1, sy1 + dy, sx2, sy2 + dy)
                    return (a, b), title, status
        return None, "", ""

    # ---------- gửi quân ----------
    def read_queue(self, frame):
        """(đang dùng, tối đa) của "Hàng đợi k/N". Khung đầu có thể chụp lúc bảng còn đang hiện: chụp lại vài lần."""
        for i in range(4):
            if i:
                time.sleep(0.2)
                frame = self.dev.capture()
            m = re.search(r"hangdoi(\d)/(\d)", self.line_text(frame, *QUEUE_LINE, scale=2.0))
            if m:
                return int(m.group(1)), int(m.group(2))
        return None

    def send_field_army(self) -> bool:
        """Trong bảng hàng đợi: kéo một đạo đang về / đứng chờ vào cờ."""
        frame = self.dev.capture()
        states = ("idle", "return")
        cands = [(x, y, c) for x, y, c in find_badges(frame, *SELECT_BADGES) if c in states]
        cands.sort(key=lambda b: (states.index(b[2]), b[1]))
        for bx, by, state in cands:
            self.dev.tap(bx - 31, by - 45)          # chân dung nằm trên-trái huy hiệu
            frame, pos, _ = self.wait_text(lambda t: re.fullmatch(r"hanh.?uan", t) is not None,
                                           CARD_REGION, timeout=4.0)
            if pos is None:
                continue
            self.save(frame, f"field_{state}")
            if self.dry_run:
                self.log(f"   [dry-run] sẽ kéo đạo {state} vào cờ")
                return False
            self.dev.tap(*pos)
            time.sleep(1.5)
            self.log(f"   đã kéo một đạo {'đứng chờ' if state == 'idle' else 'đang về'} vào cờ")
            return True
        return False

    def multi_on(self, frame) -> bool:
        """Màn Quân Mới đang ở chế độ Chọn Nhiều? Khi đó cả màn dịch trái: HÀNH QUÂN ở x~1020 thay vì ~1160."""
        pos = self.find_btn(frame, "hanhquan", MARCH_REGION)
        if pos:
            return pos[0] < 1090
        return any("chonnhieu" in t for _, _, t in self.texts(frame, 1290, 120, 1600, 185))

    def close_dialog(self):
        """Đóng bảng CỨU VIỆN / Quân Mới (nhận bằng mẫu nút). Ở chế độ Chọn Nhiều nút X dời sang trái."""
        for _ in range(3):
            frame = self.dev.capture()
            if self.find_btn(frame, "hanhquan", MARCH_REGION):
                self.dev.tap(*(MULTI_CLOSE if self.multi_on(frame) else DIALOG_CLOSE))
            elif self.find_btn(frame, "gianhap", DIALOG_REGION):
                self.dev.tap(*DIALOG_CLOSE)
            else:
                return
            time.sleep(0.6)

    def send_new_armies(self, quanmoi_pos, free: int) -> int:
        """Quân Mới -> (Chọn Nhiều | ô đội hình + TỐI ĐA) -> HÀNH QUÂN.
        Trả số đạo đã gửi, 0 nếu không gửi, -1 nếu trong thành hết lính."""
        self.dev.tap(*quanmoi_pos)
        frame, march_pos = self.wait_btn("hanhquan", MARCH_REGION, timeout=4.0)
        if march_pos is None:
            self.save(frame, "no_hanhquan")
            self.log("   không thấy nút HÀNH QUÂN; đóng màn Quân Mới")
            self.close_dialog()
            return 0
        want_multi = bool(self.cfg.get("multi_select")) and free > 1
        on = march_pos[0] < 1090
        if on != want_multi:
            # game nhớ trạng thái ô Chọn Nhiều giữa các lần mở: chỉ chạm khi cần đổi
            self.dev.tap(*(MULTI_BOX_ON if on else MULTI_BOX))
            end = time.time() + 2.5
            while time.time() < end:
                frame = self.dev.capture()
                pos = self.find_btn(frame, "hanhquan", MARCH_REGION)
                if pos and (pos[0] < 1090) == want_multi:
                    march_pos, on = pos, want_multi
                    break
            if on != want_multi:
                self.log(f"   không {'bật' if want_multi else 'tắt'} được Chọn Nhiều; giữ nguyên")
        if not on:
            presets = [p for p in (self.cfg.get("presets") or []) if p in PRESET_BTNS]
            if presets:
                slot = presets[self._preset_i % len(presets)]
                self._preset_i += 1
                self.dev.tap(*PRESET_BTNS[slot])
                time.sleep(0.8)
                frame = self.dev.capture()
            if self.cfg.get("fill_max", True):
                # TỐI ĐA nạp đầy quân cho đạo; khi đã đầy, nút này thành XÓA (mẫu không khớp) -> không bấm.
                btn = self.find_btn(frame, "toida", MAX_REGION)
                if btn:
                    self.dev.tap(*btn)
                    end = time.time() + 1.5
                    while time.time() < end:
                        frame = self.dev.capture()
                        if not self.find_btn(frame, "toida", MAX_REGION):
                            break
        troops_line = self.line_text(frame, *(TROOPS_LINE_MULTI if on else TROOPS_LINE))
        troops = cap = None
        m = re.search(r"doiquan[:;.]?([\do.,]+)/([\do.,]+)", troops_line)
        if m:
            troops = parse_int(m.group(1).replace("o", "0"))
            cap = parse_int(m.group(2).replace("o", "0"))
        if self.cfg.get("save_shots"):
            self.save(frame, "before_march")
        what = f"Chọn Nhiều ({free} ô trống)" if on else "1 đạo"
        if troops == 0:
            self.log("   đội quân 0 lính (trong thành hết lính); đóng màn Quân Mới")
            self.close_dialog()
            return -1
        if self.dry_run:
            self.log(f"   [dry-run] sẽ bấm HÀNH QUÂN: {what}, đội quân {troops}/{cap}; đóng lại")
            self.close_dialog()
            return 0
        self.check_stop()
        self.dev.tap(*march_pos)
        end = time.time() + 6.0
        while time.time() < end:
            frame = self.dev.capture()
            if self.hud.screen_kind(frame) == "world_map" and not self.find_btn(frame, "hanhquan", MARCH_REGION) \
                    and not self.find_btn(frame, "quanmoi", QUEUE_REGION):
                self.log(f"   HÀNH QUÂN: {what}, đội quân {troops}/{cap}")
                if self.cfg.get("save_shots"):
                    self.save(frame, "sent")
                return free if on else 1
        self.save(frame, "march_unconfirmed")
        msg = [t for _, _, t in self.texts(frame, 300, 250, 1300, 650)]
        self.log(f"   bấm HÀNH QUÂN nhưng game không nhận (chữ trên màn hình: {msg[:6]}); đóng lại")
        self.recover()
        return 0

    # ---------- công trình đã lưu ----------
    def mark_lost(self, why: str):
        """Công trình đã chọn không còn: đánh dấu mất và dừng (không nhồi sang chỗ khác)."""
        self.log(f"MẤT CÔNG TRÌNH: {why}; dừng nhồi")
        if self.target_id:
            store.update(self.target_id, lost=True, status=f"mất: {why}", checked=time.strftime("%H:%M:%S"))
        raise Stop(f"mất công trình: {why}")

    def check_identity(self, title: str, status: str, cap):
        """Bảng CỨU VIỆN vừa mở có đúng loại công trình đã lưu không; ghi lại sức chứa / tình trạng."""
        kind = store.kind_of(title)
        cond = ""
        m = re.search(r"tinhtrang[:;.]?(.*)$", status or "")
        if m:
            cond = m.group(1)
        dur = re.search(r"doben[:;.]?(\d+)%", status or "")
        self.last_info = {"title": title, "kind": kind, "capacity": list(cap) if cap else None,
                          "condition": cond, "durability": int(dur.group(1)) if dur else None,
                          "time": time.strftime("%H:%M:%S")}
        if not self.target_id:
            return
        saved = store.get(self.target_id) or {}
        if saved.get("kind") and kind and kind not in ("khac",) and saved["kind"] != kind:
            self.mark_lost(f"tại {self.target} giờ là '{title}' ({store.KIND_VI.get(kind)}), "
                           f"không phải {store.KIND_VI.get(saved['kind'])} đã lưu")
        fields = {"capacity": self.last_info["capacity"], "condition": cond,
                  "durability": self.last_info["durability"], "checked": self.last_info["time"],
                  "status": "đang giữ", "lost": False}
        if not saved.get("kind") and kind:
            fields["kind"] = kind
        store.update(self.target_id, **fields)

    def inspect(self) -> dict:
        """Tới công trình, mở bảng CỨU VIỆN, đọc thông tin rồi đóng. Không gửi quân."""
        x, y = self.target
        if not self.goto(x, y):
            raise RuntimeError(f"không đưa được camera tới {x},{y}")
        hit = self.open_structure_panel()
        if not hit:
            raise RuntimeError(f"không thấy công trình của liên minh tại {x},{y} (không có nút CỨU VIỆN)")
        self.dev.tap(*hit[0])
        frame, _ = self.wait_btn("gianhap", DIALOG_REGION, timeout=3.0)
        cap, title, status = self.read_capacity(frame)
        self.check_identity(title, status, cap)
        self.close_dialog()
        self.log(f"Kiểm tra {x},{y}: {self.last_info}")
        return self.last_info

    # ---------- gọi quân về ----------
    def recall_all(self, limit: int = 9) -> int:
        """Gọi mọi đạo của mình đang đồn trú ở công trình về thành. Trả số đạo đã gọi.
        Chỉ đạo của mình mới có nút mũi tên vàng; đạo đội trưởng đồn trú có thêm hộp xác nhận "CÓ"."""
        x, y = self.target
        done = 0
        misses = 0
        while done < limit and misses < 2:
            self.check_stop()
            if not self.goto(x, y):
                break
            hit = self.open_structure_panel()
            if not hit:
                break
            self.dev.tap(*hit[0])
            frame, _ = self.wait_btn("gianhap", DIALOG_REGION, timeout=3.0)
            pos = self.find_btn(frame, "recall", GARRISON_REGION, thr=0.8)
            if not pos:
                # danh sách dài: kéo lên để thấy các đạo bên dưới
                self.dev.swipe(800, 800, 800, 520)
                time.sleep(0.8)
                frame = self.dev.capture()
                pos = self.find_btn(frame, "recall", GARRISON_REGION, thr=0.8)
            if not pos:
                misses += 1
                self.close_dialog()
                continue
            if self.dry_run:
                self.log(f"   [dry-run] sẽ gọi về đạo ở hàng y={pos[1]}")
                self.close_dialog()
                return 0
            self.dev.tap(*pos)
            frame, yes = self.wait_btn("confirm_yes", (300, 500, 1300, 760), timeout=1.5)
            if yes:
                self.dev.tap(*yes)          # "Đội quân của ngài là đội trưởng đồn trú ... rời khỏi?" -> CÓ
                time.sleep(0.8)
            done += 1
            misses = 0
            self.log(f"   đã gọi về {done} đạo")
            time.sleep(0.8)
            self.close_dialog()
        self.log(f"Gọi quân về: {done} đạo rời {x},{y}")
        return done

    # ---------- một vòng nhồi ----------
    def cycle(self) -> str:
        self.stats["cycles"] += 1
        t0 = time.time()
        x, y = self.target
        if not self.goto(x, y):
            return "error"
        hit = self.open_structure_panel()
        if not hit:
            self._miss += 1
            self.log(f"   không mở được panel công trình tại {x},{y} (không thấy nút CỨU VIỆN, lần {self._miss})")
            if self._miss >= self.cfg.get("lost_after_misses", 3):
                self.mark_lost(f"không còn công trình của liên minh tại {x},{y} sau {self._miss} lần thử "
                               f"(bị đốt mất / bị phá / bị chiếm?)")
            return "error"
        self._miss = 0
        self.dev.tap(*hit[0])
        frame, join = self.wait_btn("gianhap", DIALOG_REGION, timeout=3.0)
        cap, title, status = self.read_capacity(frame)
        self.check_identity(title, status, cap)
        title = title or "congtrinh"
        cap_s = f"{cap[0]:,}/{cap[1]:,}".replace(",", ".") if cap else "?"
        if cap and cap[1] - cap[0] < self.cfg.get("min_room", 5000):
            self.log(f"{title}: sức chứa cứu viện {cap_s} -> đã đầy, chờ")
            self.close_dialog()
            self.stats["full"] += 1
            return "full"
        if not join:
            self.save(frame, "no_join")
            self.log(f"{title}: sức chứa {cap_s}, không thấy 'Chạm để gia nhập'; đóng")
            self.close_dialog()
            return "error"
        self.dev.tap(*join)
        frame, qm_pos = self.wait_btn("quanmoi", QUEUE_REGION, timeout=2.5)
        queue = self.read_queue(frame)
        if queue is None and qm_pos is None and not self.on_select_screen(frame):
            self.save(frame, "no_select")
            self.log(f"{title}: không mở được bảng hàng đợi")
            self.recover()
            return "error"
        used, total = queue if queue else (None, None)
        limit = min(total, self.cfg.get("max_marches") or total) if total else None
        free = (limit - used) if limit is not None else (1 if qm_pos else 0)
        self.log(f"{title} ({x},{y}): sức chứa {cap_s}, hàng đợi {used}/{total}")
        if free <= 0 and not self.cfg.get("use_field_armies"):
            self.log("   hết ô hành quân trống; chờ đạo chết / về")
            self.leave_select()
            self.stats["queue_full"] += 1
            return "queue_full"
        sent = 0
        if self.cfg.get("use_field_armies") and self.send_field_army():
            sent += 1
        elif free > 0 and qm_pos:
            n = self.send_new_armies(qm_pos, free)
            if n < 0:
                self.recover()
                self.stats["no_troops"] = self.stats.get("no_troops", 0) + 1
                return "no_troops"
            sent += n
        else:
            self.leave_select()
            self.stats["queue_full"] += 1
            return "queue_full"
        if not sent:
            frame = self.dev.capture()
            if self.on_select_screen(frame) or self.find_btn(frame, "hanhquan", MARCH_REGION):
                self.recover()
        self.stats["sent_marches"] += sent
        self.log(f"   vòng nhồi mất {time.time() - t0:.1f} giây")
        return "sent" if sent else ("dry" if self.dry_run else "error")

    def run(self, once: bool = False):
        x, y = self.target
        self.log(f"Bắt đầu nhồi lính vào công trình tại X:{x} Y:{y}"
                 f" (Chọn Nhiều={'bật' if self.cfg.get('multi_select') else 'tắt'},"
                 f" tối đa {self.cfg.get('max_marches') or 'mọi'} đạo, dry-run={self.dry_run})")
        errors = 0
        try:
            while True:
                self.check_stop()
                try:
                    res = self.cycle()
                except Stop:
                    raise
                except Exception as e:  # noqa: BLE001 - một vòng hỏng không làm dừng cả bot
                    self.log(f"   lỗi: {e!r}")
                    self.save(self.dev.capture(), "exception")
                    res = "error"
                if res == "error":
                    errors += 1
                    self.stats["errors"] += 1
                    if errors >= self.cfg.get("max_errors", 8):
                        self.log(f"Dừng: {errors} lỗi liên tiếp")
                        break
                    self.recover()
                else:
                    errors = 0
                self.state = {"sent": "vừa gửi quân, nhồi tiếp", "full": "cờ đã đầy, chờ",
                              "queue_full": "hết ô hành quân trống, chờ đạo chết / về",
                              "no_troops": "trong thành hết lính, chờ", "dry": "chạy thử xong một vòng",
                              "error": f"lỗi ({errors} lần liên tiếp), thử lại"}.get(res, res)
                if once:
                    break
                wait = {"sent": self.cfg.get("wait_after_send", 1),
                        "full": self.cfg.get("wait_when_full", 20),
                        "queue_full": self.cfg.get("wait_when_queue_full", 15),
                        "no_troops": self.cfg.get("wait_when_no_troops", 30)}.get(res, 5)
                self.sleep(wait)
        except (Stop, KeyboardInterrupt) as e:
            self.log(f"Dừng: {e or 'Ctrl+C'}")
        finally:
            self.log(f"Thống kê: {self.stats}")
            if not getattr(self, "keep_lock", False):
                try:
                    lock_path(self.name).unlink()
                except OSError:
                    pass
