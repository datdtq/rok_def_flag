"""Danh sách công trình đã lưu (cờ, đèo, pháo đài trung tâm...) trong data/targets.json.

Cờ / đèo / pháo đài luôn đứng cố định. Bot chỉ nhồi lính vào đúng công trình đã chọn; nếu ở tọa độ đó
không còn công trình của liên minh mình (bị đốt mất, bị R4/R5 phá, đèo bị chiếm) thì công trình được
đánh dấu "mất" và bot dừng, không tự chuyển sang công trình khác.
"""

from __future__ import annotations

import json
import threading
import time
import uuid

from .device import ROOT

PATH = ROOT / "data" / "targets.json"
KIND_VI = {"co": "Cờ liên minh", "phaodai": "Pháo đài", "deo": "Đèo", "khac": "Công trình", "": "Chưa rõ"}
_lock = threading.Lock()


def kind_of(title: str) -> str:
    """Loại công trình từ tiêu đề bảng CỨU VIỆN (đã chuẩn hóa, OCR có thể thiếu chữ)."""
    t = title or ""
    if not t:
        return ""
    if "phao" in t or "daitrung" in t:
        return "phaodai"
    if "ham" in t or "deo" in t or "quan" in t:
        return "deo"
    if t.startswith("co") or "colien" in t or "linminh" in t or "lienminh" in t:
        return "co"
    return "khac"


def load() -> list[dict]:
    with _lock:
        try:
            return json.loads(PATH.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []


def save(items: list[dict]):
    with _lock:
        PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(PATH)


def get(tid: str) -> dict | None:
    return next((t for t in load() if t["id"] == tid), None)


def find_xy(x: int, y: int) -> dict | None:
    return next((t for t in load() if abs(t["x"] - x) <= 1 and abs(t["y"] - y) <= 1), None)


def add(name: str, x: int, y: int, kind: str = "") -> dict:
    items = load()
    old = next((t for t in items if abs(t["x"] - x) <= 1 and abs(t["y"] - y) <= 1), None)
    if old:
        if name:
            old["name"] = name
        save(items)
        return old
    t = {"id": uuid.uuid4().hex[:8], "name": name or f"{KIND_VI.get(kind, 'Công trình')} {x},{y}",
         "x": int(x), "y": int(y), "kind": kind, "status": "chưa kiểm tra", "lost": False,
         "capacity": None, "condition": "", "checked": None, "added": time.strftime("%Y-%m-%d %H:%M")}
    items.append(t)
    save(items)
    return t


def update(tid: str, **fields) -> dict | None:
    items = load()
    for t in items:
        if t["id"] == tid:
            t.update(fields)
            save(items)
            return t
    return None


def remove(tid: str):
    save([t for t in load() if t["id"] != tid])
