# Install: pip install pandas pandas-ta requests schedule
# Uses Kraken public API — no account or API key needed

import requests, schedule, time, pandas as pd
import pandas_ta as ta
from datetime import datetime

# ── YOUR CREDENTIALS ─────────────────────────────────────────────

TELEGRAM_TOKEN = "8818441849:AAEJ2gRsaL50Kf76mFEvJLejszMgsYcpnl8"


CHAT_ID        = "5937532352"


# ── Settings ─────────────────────────────────────────────────────
MIN_SCORE = 6     # alert threshold out of 9

INTERVAL  = 1440  # 1440 minutes = 1 day

CANDLES   = 200   # candles to fetch (200 days of history)

# ── Watchlist — Kraken pair names ────────────────────────────────
WATCHLIST = [
    "XBTUSD",   # Bitcoin
    "ETHUSD",   # Ethereum
    "SOLUSD",   # Solana
    "XRPUSD",   # XRP
    "DOGEUSD",  # Dogecoin
    "ADAUSD",   # Cardano
    "LINKUSD",  # Chainlink
    "AVAXUSD",  # Avalanche
    "HYPEUSD",  # Hyperliquid
    "TAOUSD",   # Bittensor
]

# ── Fetch daily candles from Kraken ──────────────────────────────
def get_candles(pair):
    url    = "https://api.kraken.com/0/public/OHLC"
    params = {"pair": pair, "interval": INTERVAL}
    resp   = requests.get(url, params=params, timeout=15)
    resp.raise_for_status()
    data   = resp.json()

    if data.get("error"):
        raise ValueError(f"Kraken error: {data['error']}")

    result_key = [k for k in data["result"] if k != "last"][0]
    raw        = data["result"][result_key]

    df = pd.DataFrame(raw, columns=[
        "time", "open", "high", "low", "close", "vwap", "volume", "count"
    ])
    df["time"] = pd.to_datetime(df["time"], unit="s")
    for col in ["open", "high", "low", "close", "volume"]:
        df[col] = df[col].astype(float)
    df = df.set_index("time")
    return df.iloc[:-1]  # drop today's still-open candle

# ── Score a single pair ───────────────────────────────────────────
def score_ticker(pair):
    df = get_candles(pair)
    if len(df) < 60:
        return None

    df["ema50"] = ta.ema(df["close"], length=50)
    df["rsi"]   = ta.rsi(df["close"], length=14)
    macd_df    = ta.macd(df["close"], fast=12, slow=26, signal=9)
    df         = df.join(macd_df).dropna()

    if len(df) < 10:
        return None

    r    = df.iloc[-1]
    prev = df.iloc[-2]
    sup  = df["low"].rolling(20).min().iloc[-1]
    res  = df["high"].rolling(20).max().iloc[-1]
    m    = "MACD_12_26_9"
    ms   = "MACDs_12_26_9"
    mh   = "MACDh_12_26_9"

    long_checks = {
        "Above 50 EMA":    r["close"] > r["ema50"],
        "Higher lows":     r["low"]   > prev["low"],
        "Near support":    r["close"] <= sup * 1.02,
        "Room to resist":  (res - r["close"]) / r["close"] > 0.03,
        "RSI 40-55":       40 <= r["rsi"] <= 55,
        "RSI turning up":  r["rsi"] > prev["rsi"],
        "Hist shrinking":  r[mh] < 0 and r[mh] > prev[mh],
        "MACD crossover":  r[m] > r[ms] and prev[m] <= prev[ms],
        "No divergence":   not (r["close"] > df["close"].iloc[-6] and r[m] < df[m].iloc[-6]),
    }

    short_checks = {
        "Below 50 EMA":     r["close"] < r["ema50"],
        "Lower highs":      r["high"]  < prev["high"],
        "Near resistance":  r["close"] >= res * 0.98,
        "Room to support":  (r["close"] - sup) / r["close"] > 0.03,
        "RSI 45-60":        45 <= r["rsi"] <= 60,
        "RSI turning down": r["rsi"] < prev["rsi"],
        "Hist shrinking":   r[mh] > 0 and r[mh] < prev[mh],
        "MACD crossunder":  r[m] < r[ms] and prev[m] >= prev[ms],
        "No bull diverge":  not (r["close"] < df["close"].iloc[-6] and r[m] > df[m].iloc[-6]),
    }

    return {
        "price":        r["close"],
        "rsi":          r["rsi"],
        "long_score":   sum(long_checks.values()),
        "short_score":  sum(short_checks.values()),
        "long_checks":  long_checks,
        "short_checks": short_checks,
    }

# ── Telegram ─────────────────────────────────────────────────────
def send_telegram(msg):
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    try:
        requests.post(url, json={"chat_id": CHAT_ID, "text": msg, "parse_mode": "HTML"}, timeout=10)
    except Exception as e:
        print(f"Telegram error: {e}")

def quality(score):
    return "★ HIGH" if score >= 8 else "◆ MODERATE" if score >= 6 else "▲ WEAK"

def build_message(pair, direction, score, checks, price, rsi):
    arrow = "▲" if direction == "LONG" else "▼"
    rows  = "\n".join(f"{'✅' if v else '❌'} {k}" for k, v in checks.items())
    return (
        f"<b>🔔 {arrow} {direction}: {pair}</b>\n"
        f"Score: <b>{score}/9</b> — {quality(score)}\n"
        f"Price: ${price:,.4f}  |  RSI: {rsi:.1f}\n"
        f"Time: {datetime.utcnow().strftime('%Y-%m-%d %H:%M')} UTC\n\n"
        + rows
    )

# ── Main scan ─────────────────────────────────────────────────────
def scan_all():
    print(f"\n[{datetime.utcnow().strftime('%Y-%m-%d %H:%M')} UTC] Scanning {len(WATCHLIST)} pairs...")
    for pair in WATCHLIST:
        try:
            result = score_ticker(pair)
            if result is None:
                print(f"  {pair}: not enough data")
                continue

            ls = result["long_score"]
            ss = result["short_score"]
            print(f"  {pair}: long={ls}/9  short={ss}/9  price=${result['price']:,.2f}")

            if ls >= MIN_SCORE:
                send_telegram(build_message(pair, "LONG",  ls, result["long_checks"],  result["price"], result["rsi"]))
            if ss >= MIN_SCORE:
                send_telegram(build_message(pair, "SHORT", ss, result["short_checks"], result["price"], result["rsi"]))

        except Exception as e:
            print(f"  {pair} error: {e}")
        time.sleep(1)

# ── Schedule once daily at 00:05 UTC (5 min after daily candle closes) ──

schedule.every().day.at("00:05").do(scan_all)


# Startup message + immediate first scan
send_telegram("<b>✅ Crypto Swing Scanner started</b>\nTimeframe: Daily (1D)\nExchange: Kraken\nWatching: " + ", ".join(WATCHLIST))
print("Scanner running on daily candles. Scans once per day at 00:05 UTC.")
scan_all()

while True:
    schedule.run_pending()
    time.sleep(30)