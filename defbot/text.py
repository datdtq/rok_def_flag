"""Chuẩn hóa chữ OCR tiếng Việt để so khớp: bỏ dấu, chữ thường, bỏ khoảng trắng."""

import re
import unicodedata


def norm(text: str) -> str:
    t = unicodedata.normalize("NFKD", str(text).lower().replace("đ", "d"))
    return re.sub(r"\s+", "", "".join(c for c in t if not unicodedata.combining(c)))


def parse_int(s: str) -> int | None:
    digits = re.sub(r"\D", "", s or "")
    return int(digits) if digits else None
