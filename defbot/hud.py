"""Đọc HUD: loại màn hình, tọa độ camera, kiểu zoom, số đạo đang hoạt động.

Mọi vùng cắt tính theo khung chuẩn 1600x900.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
from rapidocr_onnxruntime import RapidOCR

ASSETS = Path(__file__).resolve().parent / "assets"

_COORD_RE = re.compile(r"X[:;.]?(\d{1,4})\D{0,3}Y[:;.]?(\d{1,4})", re.I)
_MARCH_RE = re.compile(r"([0-9])\s*/\s*([1-9])")
# Vị trí chữ "#C… X:… Y:…" theo trục x: HUD thu gọn (mức 2/3) và HUD đầy đủ (mức 1)
_COORD_CROPS = {"collapsed": (95, 300), "expanded": (335, 545)}


@dataclass
class HudState:
    screen: str                 # 'world_map' | 'city' | 'unknown'
    x: int | None = None        # tọa độ camera
    y: int | None = None
    hud: str = "unknown"        # 'expanded' = mức 1 (cận cảnh) | 'collapsed' = mức 2/3 (icon)
    marches: tuple[int, int] | None = None  # (đang dùng, tối đa); None = không đọc được

    @property
    def has_coords(self) -> bool:
        return self.x is not None and self.y is not None


class HudReader:
    def __init__(self):
        self.ocr = RapidOCR()
        self._last_hud = "collapsed"
        self.tpl_city = cv2.imread(str(ASSETS / "city-navigation.png"))
        self.tpl_world = cv2.imread(str(ASSETS / "world-map-navigation.png"))
        if self.tpl_city is None or self.tpl_world is None:
            raise FileNotFoundError(f"Thiếu mẫu nút điều hướng trong {ASSETS}")

    def _texts(self, img: np.ndarray, scale: float = 2.0):
        """Trả [(x_trái_trong_ảnh_gốc, chữ, độ_tin)]."""
        big = cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        res, _ = self.ocr(big)
        return [(min(p[0] for p in box) / scale, text, float(conf)) for box, text, conf in (res or [])]

    def screen_kind(self, frame: np.ndarray) -> str:
        roi = frame[740:900, 0:160]
        sc = float(cv2.matchTemplate(roi, self.tpl_city, cv2.TM_CCOEFF_NORMED).max())
        sw = float(cv2.matchTemplate(roi, self.tpl_world, cv2.TM_CCOEFF_NORMED).max())
        if max(sc, sw) < 0.65:
            return "unknown"
        return "city" if sc > sw else "world_map"

    def read_coords(self, frame: np.ndarray) -> tuple[int | None, int | None, str]:
        """Tọa độ camera ở thanh trên cùng. Chữ nằm bên trái (x<300) khi HUD thu gọn."""
        # Đường nhanh: chỉ nhận dạng chữ trên vùng cắt cố định (bỏ bước dò chữ, ~30 ms).
        order = ["collapsed", "expanded"] if self._last_hud != "expanded" else ["expanded", "collapsed"]
        for kind in order:
            x1, x2 = _COORD_CROPS[kind]
            crop = cv2.resize(frame[8:46, x1:x2], None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
            res, _ = self.ocr(crop, use_det=False, use_cls=False)
            for text, conf in (res or []):
                m = _COORD_RE.search(str(text).replace(" ", ""))
                if m and float(conf) >= 0.6 and int(m.group(1)) <= 1200 and int(m.group(2)) <= 1200:
                    self._last_hud = kind
                    return int(m.group(1)), int(m.group(2)), kind
        # Đường chậm: dò chữ trên cả thanh trên (khi bị che hoặc lệch vị trí).
        x0 = 60
        for left, text, _ in self._texts(frame[0:56, x0:620]):
            m = _COORD_RE.search(text.replace(" ", ""))
            if m:
                cx, cy = int(m.group(1)), int(m.group(2))
                if cx <= 1200 and cy <= 1200:
                    return cx, cy, ("collapsed" if left + x0 < 300 else "expanded")
        return None, None, "unknown"

    def read_marches(self, frame: np.ndarray) -> tuple[int, int] | None:
        for _, text, conf in self._texts(frame[150:240, 1440:1600]):
            m = _MARCH_RE.search(text)
            if m and conf >= 0.7:
                used, total = int(m.group(1)), int(m.group(2))
                if used <= total <= 9:      # acc có 5, 6 hoặc 7 đạo
                    return used, total
        return None

    def read(self, frame: np.ndarray, with_marches: bool = False) -> HudState:
        st = HudState(screen=self.screen_kind(frame))
        if st.screen == "world_map":
            st.x, st.y, st.hud = self.read_coords(frame)
            if with_marches:
                st.marches = self.read_marches(frame)
        return st


_BADGE_TPLS: list[tuple[str, np.ndarray]] | None = None


def _badge_templates():
    global _BADGE_TPLS
    if _BADGE_TPLS is None:
        _BADGE_TPLS = []
        for f in sorted((ASSETS / "badges").glob("*.png")):
            img = cv2.imread(str(f))
            if img is not None:
                _BADGE_TPLS.append((f.stem.split("_")[0], img))     # march | gather | return
    return _BADGE_TPLS


def find_badges(frame: np.ndarray, x: int, y1: int, y2: int, limit: int | None = None,
                min_score: float = 0.6) -> list[tuple[int, int, str]]:
    """Tìm huy hiệu trạng thái đạo quân dọc theo cột x. Trả [(x, y, trạng thái)] từ trên xuống.

    'march'  = đang hành quân tới đích (dấu chân xanh)
    'gather' = đang đào (cuốc chim xanh)
    'return' = đang quay về thành (mũi tên vòng cam)
    So khớp với hình huy hiệu cắt từ ảnh thật (assets/badges), nên không bị nhiễu bởi nền
    chân dung hay ánh sáng ngày/đêm. `limit` = số đạo đang ở ngoài (đọc từ "k/5").
    """
    x0 = max(0, x - 26)
    strip = frame[y1:y2, x0:x + 27]
    hits = []
    for state, tpl in _badge_templates():
        if strip.shape[0] < tpl.shape[0] or strip.shape[1] < tpl.shape[1]:
            continue
        res = cv2.matchTemplate(strip, tpl, cv2.TM_CCOEFF_NORMED)
        ys, xs = np.where(res >= min_score)
        for yy, xx in zip(ys, xs):
            hits.append((float(res[yy, xx]), int(xx) + x0 + tpl.shape[1] // 2, int(yy) + y1 + tpl.shape[0] // 2, state))
    hits.sort(reverse=True)
    kept = []
    for sc, bx, by, state in hits:
        # Real badges are >= 96 px apart (HUD) or 150 px (queue). A portrait's red/orange
        # crown gem can match a template ~50 px from the real badge, so suppress anything
        # closer than 60 px to a stronger hit.
        if all(abs(by - k[1]) > 60 for k in kept):
            kept.append((bx, by, state))
    kept.sort(key=lambda k: k[1])
    return kept[:limit] if limit is not None else kept
