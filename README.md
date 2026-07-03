# Forex Screener — Daily Watchlist Generator

Tool lọc watchlist forex/vàng theo phong cách trade của Kelvin (D1 bối cảnh + H4 setup,
EMA21 + Supertrend 10,3). Xem `forex-screener-BRD.md` cho spec đầy đủ.

**Đây là decision support, KHÔNG phải bot đặt lệnh.** Screener nói "đáng theo dõi",
người quyết định vào lệnh.

## Setup (một lần)

```bash
python3 -m venv .venv
.venv/bin/pip install pytest mplfinance
# .env (đã gitignore): TWELVEDATA_API_KEY=<key từ twelvedata.com, gói free>
```

## Lệnh

```bash
.venv/bin/python -m screener run                 # quét 6 cặp + DXY, in bảng A/B/Skip
.venv/bin/python -m screener run --format json   # JSON cho agent parse
.venv/bin/python -m screener run --quiet         # im lặng nếu không có A/B (dùng cho cron)
.venv/bin/python -m screener run --charts        # kèm PNG 2-panel cho các cặp A/B
.venv/bin/python -m screener news                # brief tin đỏ hôm nay + tuần (giờ VN)
.venv/bin/python -m screener chart XAUUSD        # vẽ PNG thủ công (cả DXY)
.venv/bin/python -m screener calibrate XAUUSD    # đối chiếu nến/EMA với TradingView
```

Một lần `run` mất ~100 giây (pacing 8 call/phút của TwelveData free tier).

## Dành cho agent

- **Exit code của `run`**: `0` = có cặp A/B đáng xem → báo cho user; `1` = không có gì
  (silent day — đừng spam); `2` = lỗi data toàn phần → báo lỗi. Lỗi từng phần luôn
  in ra **stderr** kể cả khi `--quiet`.
- **JSON fields**: `pairs[].grade` (A/B/SKIP) + `pairs[].reason` (tiếng Việt, ngắn) +
  `pairs[].metrics` (số đo thô: `d1_slope_atr`, `h4_dist_ema_atr`, `h4_st_flip_bars_ago`,
  `nearest_level`...) — dùng metrics để diễn giải case sát ngưỡng thay vì chỉ tin nhãn.
  `dxy.strength` (+1 mạnh/−1 yếu/0), `news_flags` (cặp → tin đỏ trong 8h tới),
  `charts` (đường dẫn PNG nếu có), `has_setups`.
- **Chart PNG đọc được bằng mắt agent**: panel trên D1, dưới H4; EMA21 cam,
  Supertrend xanh/đỏ, level ngang nét đứt.
- **Lịch chạy gợi ý** (`[schedule]` trong config, chỉ là metadata): 07:00 & 12:00 UTC
  (đầu London + trước phiên Mỹ). Tool không tự schedule — tầng ngoài gọi.

## Config

Mọi ngưỡng nằm trong `config.toml` — sửa không đụng code: watchlist + symbol mapping,
ngưỡng 5 bộ lọc (`[thresholds]`), nguồn DXY (`[dxy]`), lịch tin (`[news]`), giờ chạy
(`[schedule]`). Comment trong file giải thích từng knob.

## Logs

- `logs/runs/*.json` — snapshot mỗi lần chạy (điểm + metrics). Run sau tự điền
  `outcomes` (giá đi bao nhiêu ATR sau ≥20h) cho run trước → dataset tune ngưỡng.
- `logs/charts/` — PNG theo từng lần chạy.
- `logs/calendar/` — cache lịch tin (1 file/ngày).

## Data sources

- **TwelveData** (free): 6 cặp FX + XAU/USD spot, nến 4h/1day native, UTC.
  Grid H4: 01/05/09/13/17/21 UTC (= 08/12/16/20/00/04 giờ VN).
- **Yahoo** (`DX-Y.NYB`): riêng DXY (không nguồn free nào khác có), gộp 1h→H4 offset 1h.
- **ForexFactory** JSON feed: lịch tin, cache hàng ngày, feed chết → dùng cache cũ + cảnh báo.

## Test

```bash
.venv/bin/python -m pytest tests/ -q   # 115 tests; indicator khớp Pine/TradingView
```
