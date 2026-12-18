"""Bot nhồi lính thủ cờ Rise of Kingdoms.

    .venv\\Scripts\\python main.py --x 564 --y 569          # nhồi lính vào cờ tại X:564 Y:569
    .venv\\Scripts\\python main.py --here                   # công trình đang ở giữa màn hình
    .venv\\Scripts\\python main.py --x 564 --y 569 --dry-run --once   # thử, không bấm HÀNH QUÂN
    .venv\\Scripts\\python main.py --config configs\\acc2.yaml       # acc / giả lập khác

Dừng: Ctrl+C hoặc tạo file STOP (mọi acc) / STOP_<tên acc> trong thư mục dự án.
"""

import argparse

from defbot.bot import DefBot
from defbot.device import load_config

if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Nhồi lính thủ cờ / pháo đài / đèo liên minh")
    ap.add_argument("--x", type=int, help="tọa độ X của công trình")
    ap.add_argument("--y", type=int, help="tọa độ Y của công trình")
    ap.add_argument("--here", action="store_true", help="dùng tọa độ camera hiện tại (công trình ở giữa màn hình)")
    ap.add_argument("--config", help="file cấu hình (mặc định config.yaml)")
    ap.add_argument("--serial", help="serial ADB của giả lập (ghi đè config)")
    ap.add_argument("--max-marches", type=int, help="số đạo tối đa được đưa ra cờ (ghi đè config)")
    ap.add_argument("--single", action="store_true", help="gửi từng đạo một, không dùng Chọn Nhiều")
    ap.add_argument("--field", action="store_true", help="kéo cả đạo đang về / đứng chờ ngoài bản đồ vào cờ")
    ap.add_argument("--recall", action="store_true", help="gọi mọi đạo của mình đang ở công trình về thành rồi thoát")
    ap.add_argument("--once", action="store_true", help="chỉ chạy một vòng")
    ap.add_argument("--dry-run", action="store_true", help="làm mọi bước nhưng không bấm HÀNH QUÂN")
    args = ap.parse_args()

    cfg = load_config(args.config)
    if args.serial:
        cfg["serial"] = args.serial
    if args.max_marches:
        cfg["max_marches"] = args.max_marches
    if args.single:
        cfg["multi_select"] = False
    if args.field:
        cfg["use_field_armies"] = True

    bot = DefBot(cfg, dry_run=args.dry_run)
    if args.here:
        st = bot.hud.read(bot.dev.capture())
        if not st.has_coords:
            raise SystemExit("Không đọc được tọa độ camera; hãy mở bản đồ thế giới với công trình ở giữa màn hình.")
        bot.target = (st.x, st.y)
    elif args.x is not None and args.y is not None:
        bot.target = (args.x, args.y)
    elif cfg.get("target"):
        bot.target = (int(cfg["target"]["x"]), int(cfg["target"]["y"]))
    else:
        raise SystemExit("Cần tọa độ công trình: --x X --y Y, hoặc --here, hoặc target trong config.yaml")
    if args.recall:
        bot.recall_all()
    else:
        bot.run(once=args.once)
