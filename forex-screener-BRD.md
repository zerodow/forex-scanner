# BRD — Forex Pair Screener (Daily Watchlist Generator)

**Version:** 1.0 · **Author:** Kelvin (spec drafted with Charles) · **Status:** Draft for build

---

## 1. Mục đích

Tự động lọc một watchlist cặp tiền/vàng mỗi khi nến H4 đóng, chấm điểm theo **phong cách giao dịch của Kelvin**, và gửi 1 tin tóm tắt ngắn: hôm nay nên **theo dõi cặp nào** (hạng A / B) và **bỏ cặp nào**. Mục tiêu: thay vì mở TradingView soi thủ công 7 cặp, mở lên đã biết ngay 1-2 cặp đáng tập trung.

**KHÔNG phải** bot đặt lệnh. Chỉ là công cụ **screening + cảnh báo** (decision support). Người vẫn ra quyết định cuối.

---

## 2. Bối cảnh: phong cách giao dịch (domain context)

Screener phải phản ánh đúng cách Kelvin trade:

- **Khung:** quyết định trên D1 (bối cảnh) + H4 (setup); entry tinh chỉnh ở H1 (ngoài phạm vi screener).
- **Indicator:** EMA21 + Supertrend(10,3).
- **Setup ưa thích:**
  - **With-trend pullback (hạng A):** D1 trend rõ + H4 pullback về EMA21 **cùng chiều** → chờ tiếp diễn.
  - **Counter-trend bounce / break-retest (hạng B):** D1 một hướng, H4 đảo chiều ngắn có level rõ (đáy/đỉnh + kháng cự ngang). Đánh nhỏ, quản chặt.
- **Ghét:** thị trường sideways/choppy (EMA đi ngang, giá cắt qua lại) và giá đã spike xa EMA (extended → không mua đuổi).
- **Style:** scalp / giữ ngắn, không ôm lâu.

---

## 3. Yêu cầu chức năng

### 3.1 Data
- Kéo OHLC cho watchlist mặc định: **XAUUSD, DXY, EURUSD, GBPUSD, USDJPY, NZDUSD, AUDUSD** (watchlist config được, thêm/bớt dễ).
- Cần: **D1** (range ~3-6 tháng để EMA21 ổn định) + **H4**. Nếu nguồn không có H4 native → kéo **1h** rồi **gộp thành H4**.
- Nguồn gợi ý (đã verify chạy được, free, không cần key): **Yahoo Finance chart API**
  - Endpoint: `https://query1.finance.yahoo.com/v8/finance/chart/{SYMBOL}?interval={1d|60m}&range={6mo|1mo}`
  - Symbols: gold `GC=F` (hoặc thử `XAUUSD=X`), DXY `DX-Y.NYB`, FX `EURUSD=X`, `GBPUSD=X`, `JPY=X` (USDJPY), `NZDUSD=X`, `AUDUSD=X`
  - Trả JSON: `chart.result[0].timestamp` + `indicators.quote[0].{open,high,low,close}`. Cần lọc phần tử `None`.
  - Header `User-Agent: Mozilla/5.0`.
- **Lưu ý:** gold `GC=F` là futures, lệch spot XAUUSD vài USD — chấp nhận được cho screening trend, nhưng ghi rõ nguồn.

### 3.2 Tính indicator (trong code, KHÔNG dùng LLM)
- **EMA21** trên close của D1 và H4.
- **Supertrend(10,3)** trên D1 và H4 (ATR period 10, multiplier 3).
- **Gộp H4 từ 1h:** bucket theo giờ UTC (0,4,8,12,16,20); mỗi bucket: open = open bar đầu, high = max, low = min, close = close bar cuối.
- **Quan trọng — calibrate:** biên nến H4 và giá trị EMA phải khớp gần đúng TradingView của Kelvin (broker dùng server time riêng, có thể lệch UTC). Cần 1 bước so sánh output với 1-2 giá trị EMA Kelvin đọc trên chart để hiệu chỉnh trước khi tin.

### 3.3 Logic chấm điểm (5 bộ lọc)
Với mỗi cặp, tính:
1. **D1 trend rõ?** — giá nằm hẳn 1 phía EMA21 + độ dốc EMA21 (slope) đủ lớn. Nếu EMA phẳng + giá cắt qua lại → `choppy`.
2. **Vị trí giá vs EMA21 H4** — phân loại: `pullback-to-EMA` (gần EMA, khoảng cách nhỏ) / `extended` (xa EMA quá X×ATR) / `at-EMA`.
3. **Đồng hướng D1 & H4?** — D1 trend direction so với chiều hồi/pullback H4:
   - cùng chiều = with-trend
   - ngược chiều = counter-trend
4. **Có level ngang rõ gần đó?** — phát hiện hỗ trợ/kháng cự ngang (swing high/low lặp lại, hoặc vùng giá chạm nhiều lần). (Có thể làm đơn giản v1: đánh dấu nếu có; nâng cấp sau.)
5. **Supertrend D1/H4** flip gần đây? (xác nhận momentum) + **khoảng cách tới EMA theo ATR** (đo "extended").

### 3.4 Xếp hạng
- 🟢 **A:** D1 trend rõ + H4 pullback về EMA **cùng chiều** + không extended.
- 🟡 **B:** counter-trend bounce/break có level rõ + không extended.
- 🔴 **Skip:** D1 choppy, HOẶC giá extended xa EMA, HOẶC cấu trúc không rõ.
- Ghi kèm **lý do ngắn** cho mỗi hạng.

### 3.5 Bộ lọc gốc DXY
- Tính bias USD từ **DXY (D1+H4)** trước.
- Dùng để ưu tiên: cặp USD có setup **ngược chiều DXY** (DXY yếu → ưu tiên XXXUSD long; DXY mạnh → ưu tiên USDXXX long / XXXUSD short).
- Đưa dòng "DXY: mạnh/yếu, nghiêng ..." vào output.

### 3.6 Event risk (v1 tối thiểu, v2 nâng cấp)
- v1: cảnh báo thủ công / bỏ qua.
- v2: kéo lịch kinh tế (high-impact: NFP, CPI, FOMC, họp NHTW) — nếu cặp có tin lớn trong ngày → gắn cờ ⚠️ "có tin, cân nhắc tránh vào trước tin".

### 3.7 Output & delivery
- In ra **bảng gọn** + 1 dòng tóm tắt. Ví dụ:
  > 🦊 H4 screen (19:30 VN) · DXY: yếu, nghiêng short USD
  > 🟢 XAUUSD — D1 test EMA, H4 pullback cùng chiều
  > 🟡 NZDUSD — bounce ngược D1, có base + kháng cự 0.5685
  > 🔴 EUR/GBP/JPY/AUD — choppy hoặc extended
- **Silent nếu không có cặp A/B** (tránh spam).
- Kênh: Telegram (hoặc tuỳ Kelvin).

### 3.8 Lịch chạy
- Chọn 1:
  - Mỗi H4 đóng: 6 lần/ngày (00,04,08,12,16,20 UTC + delay nhỏ)
  - **Hoặc 2 mốc vàng (khuyến nghị):** đầu phiên London (~07:00 UTC / 14h VN) + đầu phiên Mỹ (~12:30 UTC / 19h30 VN).

---

## 4. Yêu cầu phi chức năng

- **Reliability:** toàn bộ fetch + tính toán + chấm điểm làm trong **script deterministic** (Python), không phụ thuộc LLM. LLM (nếu có) chỉ diễn đạt output. Tránh lỗi kiểu "đọc file loop" / model-call flaky.
- **Idempotent:** chạy lại cùng thời điểm ra cùng kết quả.
- **Data delay:** chấp nhận trễ ~15 phút (OK cho H4/D1).
- **Config-driven:** watchlist, symbol mapping, ngưỡng (slope, ATR multiplier cho "extended"), lịch chạy — để trong 1 file config, sửa không cần đụng code.
- **Log:** ghi lại mỗi lần chạy (input snapshot + score) để review/debug + backtest cách chấm điểm sau này.

---

## 5. Ngoài phạm vi (Out of scope)

- ❌ Tự đặt lệnh / kết nối broker.
- ❌ Phân tích price-action tinh tế (mô hình nến đẹp, trendline vẽ tay, sóng Elliott). Screener chỉ lọc **cơ học** (EMA / Supertrend / level / trend). Người vẫn nhìn chart cặp được flag để quyết.
- ❌ Tín hiệu entry/SL/TP chính xác. Screener nói "đáng theo dõi", không nói "vào ở đâu".

---

## 6. Tiêu chí hoàn thành (Acceptance)

1. Chạy 1 lệnh → ra bảng A/B/skip cho 7 cặp + dòng DXY, trong vài giây.
2. Giá trị EMA21 D1/H4 khớp TradingView của Kelvin trong sai số nhỏ (đã calibrate).
3. Phân loại đúng vài case thực tế đã biết:
   - XAUUSD counter-trend bounce → B (khi giá dưới D1 EMA + H4 reclaim)
   - NZDUSD sau NFP break 0.5685 → B/A tuỳ đồng hướng
   - Cặp sideville → Skip
4. Silent khi không có A/B.
5. Chạy theo lịch, gửi tin đúng kênh.

---

## 7. Câu hỏi mở / cần chốt khi build

- Chốt **lịch chạy** (6×/ngày vs 2 mốc vàng).
- Ngưỡng cụ thể: "trend rõ" = EMA slope tối thiểu bao nhiêu? "extended" = cách EMA > mấy × ATR?
- Cách phát hiện **level ngang** tự động (v1 có thể để manual/đơn giản).
- Nguồn data cuối: Yahoo (free, có thể lệch spot) hay API trả phí (TwelveData/Polygon — khớp spot hơn, cần key)?
- Có cần lưu lịch sử score để **backtest bộ lọc** (chỉnh ngưỡng dựa trên kết quả thực) không?

---

## 8. Ghi chú kỹ thuật (đã verify)

- Yahoo chart API trả OHLC sạch cho gold `GC=F`, `NZDUSD=X`, `JPY=X` — test bằng `urllib` + header UA, timeout 30s.
- Gộp 1h→H4 theo bucket giờ UTC hoạt động tốt (đã thử: ra ~132 nến H4/tháng).
- EMA21: `k=2/(21+1)`, `ema = close*k + ema_prev*(1-k)`, seed bằng close đầu (hoặc SMA21 cho chuẩn hơn).
- Supertrend(10,3): cần ATR(10) → basic upper/lower band → final band theo close, flip khi close vượt band.
- Cẩn thận **timezone biên nến** — đây là nguồn sai số EMA lớn nhất so với chart broker.

---

_Người trade quyết định, screener chỉ thu hẹp tầm nhìn. Giữ nó đơn giản: một máy tạo shortlist đáng tin, không phải nhà tiên tri._
