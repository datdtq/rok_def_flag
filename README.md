# Bot nhồi lính thủ cờ — Rise of Kingdoms

Bot tự động "nhồi lính" (cứu viện) vào cờ liên minh, pháo đài hoặc đèo của liên minh mình trên LDPlayer.
Bot làm theo đúng cách người chơi nhồi lính trong các video hướng dẫn: bấm vào công trình → **CỨU VIỆN** →
**Chạm để gia nhập** → **Quân Mới** → **TỐI ĐA** → **HÀNH QUÂN**. Sau đó bot lặp lại liên tục: hễ có ô hành quân
trống (đạo chết, bị đánh văng về) và cờ còn chỗ thì nhồi tiếp.

Tái dùng tầng ADB/OCR của `rok_ai_agent_1` (chụp màn hình, chạm, đọc tọa độ, đọc chữ tiếng Việt).

## Yêu cầu

- Windows, Python 3.12, LDPlayer 1600×900 (16:9), game `com.rok.gp.vn` **giao diện tiếng Việt** (bot đọc chữ trên màn hình).
- Mở sẵn game, đang ở thành hoặc bản đồ thế giới.

Cài đặt (đã cài sẵn trong `.venv`):

```powershell
py -3.12 -m venv .venv
```

```powershell
.venv\Scripts\python -m pip install -r requirements.txt
```

## Giao diện chỉ huy (khuyên dùng)

```powershell
.venv\Scripts\python dashboard.py
```

Mở http://127.0.0.1:8770 trên trình duyệt. Trên giao diện:

- **Công trình đã lưu**: cờ, đèo và pháo đài đứng cố định, nên chỉ cần lưu tọa độ một lần (lưu trong
  `data/targets.json`). Thêm bằng X/Y, hoặc mở bản đồ thế giới với công trình ở giữa màn hình rồi bấm
  **Lấy công trình giữa màn hình**. Bot tự đọc loại công trình (Cờ liên minh / Pháo đài / Đèo), sức chứa,
  độ bền và tình trạng. Bấm đúp vào tên để đổi tên.
- **Nhồi lính**: bot chỉ nhồi đúng công trình đã chọn, không bao giờ tự chuyển sang công trình khác.
- **Kiểm tra**: tới công trình, đọc sức chứa và tình trạng, không gửi quân.
- **Gọi quân về**: gọi mọi đạo của mình đang đồn trú ở công trình đó về thành. Đạo đội trưởng đồn trú
  có thêm hộp "LƯU Ý"; bot tự bấm CÓ.
- **DỪNG**: dừng việc đang chạy ở bước kế tiếp.
- **Cài đặt nhồi**: số đạo tối đa, TỐI ĐA, Chọn Nhiều, thời gian chờ. Có hiệu lực ngay ở vòng kế tiếp.
- Màn hình game (cập nhật mỗi ~1 giây), số đạo đã gửi và nhật ký trực tiếp.

**Khi mất công trình.** Cờ có thể bị đốt mất (địch đánh lúc dập lửa còn cooldown), bị R4/R5 phá; đèo có thể
bị chiếm khi toàn bộ quân đồn trú bị đánh sập. Bot nhận ra theo hai cách:

1. Bấm vào tọa độ mà không thấy nút **CỨU VIỆN** liên tiếp `lost_after_misses` lần (mặc định 3), hoặc panel có
   nút tấn công (công trình đã thuộc liên minh khác).
2. Bảng CỨU VIỆN hiện loại công trình khác với loại đã lưu (ví dụ chỗ cờ cũ giờ là cờ mới của ai đó).

Khi đó công trình bị đánh dấu **MẤT** (viền đỏ) và bot dừng. Nếu công trình vẫn còn (ví dụ do lag), bấm **Đặt lại**.
Bot không bao giờ tiêu gem dập lửa.

Chỉ một việc chạy một lúc. Giao diện và dòng lệnh không chạy cùng lúc trên một acc.

## Chạy bằng dòng lệnh

Lấy tọa độ cờ: bấm vào cờ trong game, tọa độ hiện ở đầu panel (ví dụ `X:564 Y:569`).

| Việc | Lệnh |
|---|---|
| Nhồi lính vào cờ tại X, Y (chạy liên tục) | `.venv\Scripts\python main.py --x 564 --y 569` |
| Công trình đang ở giữa màn hình | `.venv\Scripts\python main.py --here` |
| Chỉ dùng 3 đạo, chừa lại các đạo khác | `.venv\Scripts\python main.py --x 564 --y 569 --max-marches 3` |
| Kéo cả đạo đang về / đứng chờ ngoài bản đồ vào cờ | thêm `--field` |
| Gửi bằng "Chọn Nhiều" (mọi ô trống trong 1 lần bấm) | đặt `multi_select: true` trong `config.yaml` |
| Gọi mọi đạo của mình ở công trình về thành | `.venv\Scripts\python main.py --x 564 --y 569 --recall` |
| Chạy thử, không bấm HÀNH QUÂN | thêm `--dry-run --once` |
| Giả lập / acc khác | `--serial emulator-5556` hoặc `--config configs\acc2.yaml` |

**Dừng bot:** Ctrl+C, hoặc tạo file `STOP` (dừng mọi acc) / `STOP_<tên acc>` trong thư mục này. Nhớ xóa file `STOP` trước khi chạy lại.

**Khi bot đang chạy, đừng thao tác trong cửa sổ LDPlayer** (bot điều khiển camera và các bảng).

Log và ảnh từng bước nằm trong `runs/<ngày_giờ>_<tên acc>/`.

## Một vòng nhồi

1. Đưa camera tới công trình bằng ô tìm tọa độ của game (kính lúp cạnh tọa độ). Đã ở đúng chỗ thì bỏ qua.
2. Chạm vào công trình ở giữa màn hình. Không trúng thì chạm thêm vài điểm quanh tâm (`tap_points`), giống mẹo
   "kéo vào tường của đèo" trong video: công trình to thì chạm vào phần tường cũng mở được panel.
   Nếu panel có nút tấn công (công trình của địch) thì bot dừng hẳn.
3. **CỨU VIỆN** → đọc `Sức Chứa Cứu Viện: a/b`. Còn trống ít hơn `min_room` thì coi như đầy, chờ `wait_when_full` giây.
4. **Chạm để gia nhập** → đọc `Hàng đợi k/N`. Đã đủ `max_marches` đạo ngoài thì chờ `wait_when_queue_full` giây.
5. **Quân Mới** → (ô đội hình trong `presets` nếu có) → **TỐI ĐA** → **HÀNH QUÂN**.
   Bot không bao giờ bấm **XÓA** (nút TỐI ĐA đổi thành XÓA khi đạo đã đầy). Đội quân 0 lính (thành hết lính)
   thì đóng lại và chờ `wait_when_no_troops` giây.
6. Nghỉ `wait_after_send` giây (mặc định 1) rồi lặp lại.

## Tốc độ

Một vòng nhồi (camera đã ở cờ → bấm cờ → CỨU VIỆN → Chạm để gia nhập → Quân Mới → TỐI ĐA → HÀNH QUÂN)
mất khoảng **5 giây**; hai đạo gửi liên tiếp mất khoảng **12 giây** (đo thật 18/12/2026: 5,4 s và 5,1 s mỗi vòng).
Bản đầu tiên mất khoảng 47 giây mỗi vòng.

Bot nhanh nhờ:
- Nhận nút bằng so khớp mẫu ảnh (`defbot/assets/buttons/`, vài ms) thay vì đọc chữ cả vùng (~1 giây mỗi lần).
- Chỉ đọc chữ một dòng ở vùng cố định (sức chứa, hàng đợi, đội quân: 20–400 ms). Khi trong cờ đã có quân, nội dung
  bảng CỨU VIỆN dịch xuống, nên bot thử vài độ lệch dọc và nhớ độ lệch lần trước.
- Chờ tới khi nút kế tiếp hiện ra thay vì ngủ cố định; không lưu ảnh khi thành công (bật `save_shots: true` để lưu).

Mỗi lần chụp màn hình qua ADB mất ~0,35 giây; phần lớn 5 giây còn lại là chờ game chạy hiệu ứng mở bảng.

Mỗi vòng gửi một đạo đầy quân. Với `multi_select: true`, bot bật **Chọn Nhiều** để mọi ô trống ra cờ trong một lần
bấm, nhưng khi đó mỗi đạo chỉ mang số "Đơn vị quân" game đặt sẵn (trên acc thử là 20.000), không được TỐI ĐA.

## Đã kiểm chứng (18/12/2026, acc thử vương quốc #3013)

- Tìm tọa độ, mở panel "Cờ Liên Minh", đọc sức chứa `0/1.500.000` và hàng đợi `0/5`.
- Gửi thật 2 đạo vào cờ X:564 Y:569 (177.000 và 164.000 quân); vòng sau đọc lại sức chứa `177.000/1.500.000`,
  tức là quân đang trên đường cũng được tính vào sức chứa.
- Giới hạn `--max-marches` dừng đúng chỗ ("hết ô hành quân trống").
- Đóng màn Quân Mới ở cả hai chế độ (nút X dời sang trái khi bật Chọn Nhiều).
- Bản nhanh: chạy liên tục, gửi 2 đạo liên tiếp (161.700 và 154.000 quân), sức chứa đọc đúng
  341.000 → 502.700 → 656.700, dừng đúng ở `--max-marches 4`.

- Gọi về 4 đạo đang ở cờ, kể cả đạo đội trưởng đồn trú (hộp LƯU Ý → CÓ).
- Giao diện: lưu cờ, Kiểm tra (Cờ liên minh, `0/1.500.000`, tình trạng Khá, độ bền 100%), Nhồi lính 1 đạo
  (177.000 quân, 5,3 giây), DỪNG, Gọi quân về. Lưu một tọa độ trống làm "cờ giả": sau 3 lần không thấy nút
  CỨU VIỆN bot đánh dấu MẤT và tự dừng.

Chưa thử: cờ đầy thật, cờ bị đốt mất thật / đèo bị chiếm thật, nhận diện chữ "Đèo" / "Pháo đài" trên bảng CỨU VIỆN, đèo / pháo đài đang bị đánh, `--field`, nhiều giả lập cùng lúc, nhánh "thành hết lính".

## Cấu trúc

```
dashboard.py       giao diện web chỉ huy (http://127.0.0.1:8770)
main.py            dòng lệnh
defbot/ui.html     trang giao diện
defbot/targets.py  danh sách công trình đã lưu (data/targets.json)
config.yaml        cấu hình (serial ADB, số đạo, thời gian chờ...)
defbot/bot.py      quy trình nhồi lính
defbot/device.py   ADB: chụp, chạm, vuốt (từ rok_ai_agent_1)
defbot/hud.py      đọc loại màn hình, tọa độ, số đạo, huy hiệu đạo quân (từ rok_ai_agent_1)
defbot/text.py     chuẩn hóa chữ OCR
defbot/assets/     mẫu nút điều hướng, huy hiệu đạo quân và các nút CỨU VIỆN / gia nhập / Quân Mới / TỐI ĐA / HÀNH QUÂN / gọi về / CÓ
```

Mọi tọa độ màn hình tính theo khung chuẩn 1600×900.

**Rủi ro:** bot vi phạm điều khoản của game và có thể làm acc bị khóa.
