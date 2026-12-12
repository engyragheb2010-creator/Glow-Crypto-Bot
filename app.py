import streamlit as st
import ccxt
import pandas as pd
import numpy as np
import requests
import shutil
import time
import json
import os
import logging
from logging.handlers import RotatingFileHandler
from datetime import datetime, timezone, timedelta

try:
    from zoneinfo import ZoneInfo
    CAIRO_TZ = ZoneInfo("Africa/Cairo")
except Exception:
    CAIRO_TZ = timezone(timedelta(hours=2))

def now_cairo():
    return datetime.now(CAIRO_TZ)

# ==========================================
# 0. إعداد سجل الأحداث المنظم والأرشفة (Structured Logging & Archiving)
# ==========================================
LOG_FILE = "paper_arena.log"
ARCHIVE_DIR = "logs_archive"

def setup_logger():
    logger = logging.getLogger("sniper_paper_arena")
    if not logger.handlers:
        logger.setLevel(logging.INFO)
        fmt = logging.Formatter("%(asctime)s | %(levelname)s | %(message)s")
        try:
            fh = RotatingFileHandler(LOG_FILE, maxBytes=2_000_000, backupCount=3, encoding="utf-8")
            fh.setFormatter(fmt)
            logger.addHandler(fh)
        except Exception:
            pass
        sh = logging.StreamHandler()
        sh.setFormatter(fmt)
        logger.addHandler(sh)
    return logger

logger = setup_logger()

def archive_and_reset_log():
    archived_path = None
    ts_tag = now_cairo().strftime("%Y-%m-%d_%H-%M-%S")

    for handler in list(logger.handlers):
        if isinstance(handler, RotatingFileHandler):
            handler.flush()
            handler.close()
            logger.removeHandler(handler)

    try:
        if os.path.exists(LOG_FILE) and os.path.getsize(LOG_FILE) > 0:
            os.makedirs(ARCHIVE_DIR, exist_ok=True)
            archived_path = os.path.join(ARCHIVE_DIR, f"paper_arena_{ts_tag}.log")
            shutil.copy2(LOG_FILE, archived_path)

        with open(LOG_FILE, "w", encoding="utf-8") as f:
            f.write("")
    except Exception as e:
        logger.warning(f"Log archive warning: {e}")

    fmt = logging.Formatter("%(asctime)s | %(levelname)s | %(message)s")
    try:
        fh = RotatingFileHandler(LOG_FILE, maxBytes=2_000_000, backupCount=3, encoding="utf-8")
        fh.setFormatter(fmt)
        logger.addHandler(fh)
    except Exception:
        pass

    logger.info(f"=== NEW PAPER ARENA SESSION STARTED (Previous log archived to: {archived_path or 'None'}) ===")
    return archived_path

# ==========================================
# 1. إعدادات الشاشة والربط السحابي (JSONBin)
# ==========================================
st.set_page_config(page_title="5-Strategy Smart Paper Arena (OKX Futures)", layout="wide")
st.title("⚔️ Sniper Bot — 5-Strategy Smart Paper Arena (OKX Futures)")

JSONBIN_BIN_ID = os.getenv "6b02bc93ffd5d16053d55d5d"
JSONBIN_API_KEY = os.geten "$2a$10$Y2gG93ZSPm0TetpeSZzUJOjJejPRL42P17olP0s3edOSXMlmWCkFi"

# ==========================================
# 2. إعدادات العملات والعمولة والذاكرة (وضع تجريبي بدون ربط حساب)
# ==========================================
SYMBOLS = [
    'SUI/USDT:USDT',
    'SOL/USDT:USDT',
    'AVAX/USDT:USDT',
    'NEAR/USDT:USDT',
    'BNB/USDT:USDT',
    'ETH/USDT:USDT'
]
SYMBOL_PRIORITY = {
    'SUI/USDT:USDT': 6,
    'SOL/USDT:USDT': 5,
    'AVAX/USDT:USDT': 4,
    'NEAR/USDT:USDT': 3,
    'BNB/USDT:USDT': 2,
    'ETH/USDT:USDT': 1
}

ACTIVE_STRATEGIES = ['breakout', 'pullback', 'range', 'scalp', 'smart']
ALL_KNOWN_KEYS = ['breakout', 'smc', 'range', 'pullback', 'scalp', 'smart']

DATA_FILE = 'trades_data_arena.json'
OKX_ROUND_TRIP_FEE = 0.0010  # 0.10% عمولة دخول وخروج واقعية على OKX
MAX_CONCURRENT_TRADES = 2    # حد أقصى صفقتين مفتوحين لكل استراتيجية

STRATEGY_TIME_RULES = {
    'scalp':    {'tf_sec': 300, 'base_candles': 12, 'grace_candles': 4},  # 60m + 20m
    'breakout': {'tf_sec': 900, 'base_candles': 24, 'grace_candles': 8},  # 6h + 2h
    'pullback': {'tf_sec': 900, 'base_candles': 24, 'grace_candles': 8},  # 6h + 2h
    'range':    {'tf_sec': 900, 'base_candles': 24, 'grace_candles': 8},  # 6h + 2h
    'smart':    {'tf_sec': 900, 'base_candles': 24, 'grace_candles': 8},  # 6h + 2h
}

DAY_ORDER = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
DAY_ARABIC = {
    "Monday": "الاثنين",
    "Tuesday": "الثلاثاء",
    "Wednesday": "الأربعاء",
    "Thursday": "الخميس",
    "Friday": "الجمعة",
    "Saturday": "السبت",
    "Sunday": "الأحد",
}

def get_default_strategy_state(start_balance=20.0):
    return {
        'active_trades': {},
        'closed_trades': [],
        'cooldowns': {},
        'realized_pnl': start_balance
    }

def get_default_data(start_balance=20.0):
    data = {'last_updated': 0.0}
    for key in ACTIVE_STRATEGIES:
        data[key] = get_default_strategy_state(start_balance)
    return data

def is_cloud_configured():
    return bool(JSONBIN_BIN_ID and JSONBIN_API_KEY)

def normalize_data(raw_data, default_start_cap=20.0):
    default = get_default_data(default_start_cap)
    if not isinstance(raw_data, dict):
        return default
    last_upd = float(raw_data.get('last_updated', 0.0) or 0.0)
    res = {'last_updated': last_upd}
    for strat_key in ACTIVE_STRATEGIES:
        if strat_key in raw_data and isinstance(raw_data[strat_key], dict):
            st_obj = raw_data[strat_key]
            for field, val in get_default_strategy_state(default_start_cap).items():
                if field not in st_obj:
                    st_obj[field] = val
            for sym, tr in st_obj.get('active_trades', {}).items():
                if isinstance(tr, dict) and 'entry' in tr:
                    entry = float(tr['entry'])
                    side = tr.get('side', 'BUY')
                    if 'tp2' not in tr or tr['tp2'] is None:
                        tr['tp2'] = tr.get('tp') or (entry * 1.022 if side == 'BUY' else entry * 0.978)
                    if 'tp1' not in tr or tr['tp1'] is None:
                        tr['tp1'] = entry * 1.011 if side == 'BUY' else entry * 0.989
                    if 'sl' not in tr or tr['sl'] is None:
                        tr['sl'] = entry * 0.989 if side == 'BUY' else entry * 1.011
                    if 'tp1_hit' not in tr:
                        tr['tp1_hit'] = False
                    if 'tp1_pnl_usd' not in tr:
                        tr['tp1_pnl_usd'] = 0.0
                    if 'tp1_pct' not in tr:
                        tr['tp1_pct'] = abs(tr['tp1'] - entry) / max(entry, 1e-9) * 100.0
                    if 'tp1_split' not in tr:
                        tr['tp1_split'] = 0.70 if strat_key == 'scalp' else 0.65
            res[strat_key] = st_obj
        else:
            res[strat_key] = get_default_strategy_state(default_start_cap)
    return res

def push_to_cloud(data):
    if not is_cloud_configured():
        return False, "Not configured"
    try:
        url = f"https://api.jsonbin.io/v3/b/{JSONBIN_BIN_ID}"
        headers = {
            "Content-Type": "application/json",
            "X-Master-Key": JSONBIN_API_KEY
        }
        res = requests.put(url, json=data, headers=headers, timeout=15)
        if res.status_code == 200:
            st.session_state['last_cloud_sync'] = now_cairo().strftime('%I:%M:%S %p')
            st.session_state['cloud_sync_error'] = None
            return True, "OK"
        else:
            err_msg = f"HTTP {res.status_code}"
            st.session_state['cloud_sync_error'] = err_msg
            logger.warning(f"Cloud push failed: {err_msg}")
            return False, err_msg
    except Exception as e:
        err_msg = str(e)
        st.session_state['cloud_sync_error'] = err_msg
        logger.error(f"Cloud push exception: {err_msg}")
        return False, err_msg

def load_data():
    local_data = None
    if os.path.exists(DATA_FILE):
        try:
            with open(DATA_FILE, 'r', encoding='utf-8') as f:
                local_data = normalize_data(json.load(f))
        except Exception as e:
            logger.warning(f"Local JSON load error: {e}")
            local_data = None

    cloud_data = None
    if is_cloud_configured():
        try:
            url = f"https://api.jsonbin.io/v3/b/{JSONBIN_BIN_ID}/latest"
            headers = {"X-Master-Key": JSONBIN_API_KEY}
            res = requests.get(url, headers=headers, timeout=15)
            if res.status_code == 200:
                raw_rec = res.json().get("record", {})
                if not any(k in raw_rec for k in ALL_KNOWN_KEYS):
                    cloud_data = get_default_data(20.0)
                else:
                    cloud_data = normalize_data(raw_rec)
                st.session_state['last_cloud_sync'] = now_cairo().strftime('%I:%M:%S %p')
                st.session_state['cloud_sync_error'] = None
            else:
                st.session_state['cloud_sync_error'] = f"Load HTTP {res.status_code}"
                logger.warning(f"Cloud load HTTP error: {res.status_code}")
        except Exception as e:
            st.session_state['cloud_sync_error'] = str(e)
            logger.error(f"Cloud load exception: {e}")

    if local_data and cloud_data:
        if local_data.get('last_updated', 0.0) > cloud_data.get('last_updated', 0.0):
            push_to_cloud(local_data)
            return local_data
        else:
            try:
                with open(DATA_FILE, 'w', encoding='utf-8') as f:
                    json.dump(cloud_data, f, ensure_ascii=False, indent=4)
            except Exception as e:
                logger.warning(f"Local JSON write error: {e}")
            return cloud_data
    elif local_data:
        push_to_cloud(local_data)
        return local_data
    elif cloud_data:
        try:
            with open(DATA_FILE, 'w', encoding='utf-8') as f:
                json.dump(cloud_data, f, ensure_ascii=False, indent=4)
        except Exception as e:
            logger.warning(f"Local JSON write error: {e}")
        return cloud_data

    return get_default_data(20.0)

def save_data():
    data = st.session_state.bot_data
    data['last_updated'] = time.time()
    try:
        with open(DATA_FILE, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=4)
    except Exception as e:
        logger.warning(f"Local JSON save error: {e}")
    push_to_cloud(data)

if 'last_cloud_sync' not in st.session_state:
    st.session_state['last_cloud_sync'] = None
if 'cloud_sync_error' not in st.session_state:
    st.session_state['cloud_sync_error'] = None
if 'data_loaded' not in st.session_state:
    st.session_state.bot_data = load_data()
    st.session_state.data_loaded = True

# ==========================================
# 3. سحب بيانات السوق العامة من OKX Futures (بدون مفاتيح API)
# ==========================================
@st.cache_resource
def get_exchange():
    ex = ccxt.okx({
        'enableRateLimit': True,
        'options': {'defaultType': 'swap'}
    })
    ex.load_markets()
    return ex

exchange = None
try:
    exchange = get_exchange()
except Exception as e:
    logger.error(f"Error connecting to OKX Public Market Data: {e}")
    st.error(f"Error connecting to OKX Public Market Data: {e}")

def fetch_live_prices_map(symbols):
    prices = {}
    if not symbols or exchange is None:
        return prices
    normalized_syms = [s if ':USDT' in s else f"{s}:USDT" for s in symbols]
    try:
        tickers = exchange.fetch_tickers(normalized_syms)
        for orig_s, norm_s in zip(symbols, normalized_syms):
            t_obj = tickers.get(norm_s) or tickers.get(orig_s)
            if t_obj and t_obj.get('last') is not None:
                prices[orig_s] = float(t_obj['last'])
    except Exception as e:
        logger.warning(f"fetch_tickers batch failed, falling back to single fetch: {e}")
        for orig_s, norm_s in zip(symbols, normalized_syms):
            try:
                last_p = exchange.fetch_ticker(norm_s).get('last')
                if last_p is not None:
                    prices[orig_s] = float(last_p)
            except Exception as inner_e:
                logger.warning(f"fetch_ticker failed for {norm_s}: {inner_e}")
    return prices

def fetch_exact_entry_price(symbol, fallback_price):
    if exchange is None:
        return float(fallback_price)
    norm_s = symbol if ':USDT' in symbol else f"{symbol}:USDT"
    try:
        last_p = exchange.fetch_ticker(norm_s).get('last')
        if last_p is not None and float(last_p) > 0:
            return float(last_p)
    except Exception as e:
        logger.warning(f"Exact entry ticker fetch failed for {norm_s}: {e}")
    return float(fallback_price)

def _compute_indicators(df):
    for col in ['open', 'high', 'low', 'close', 'volume']:
        df[col] = pd.to_numeric(df[col], errors='coerce')

    df['EMA20'] = df['close'].ewm(span=20, adjust=False).mean()
    df['EMA21'] = df['close'].ewm(span=21, adjust=False).mean()
    df['EMA50'] = df['close'].ewm(span=50, adjust=False).mean()

    delta = df['close'].diff()
    gain = delta.clip(lower=0).ewm(alpha=1/14, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1/14, adjust=False).mean()
    rs = gain / loss.replace(0, np.nan)
    df['RSI'] = (100 - (100 / (1 + rs))).fillna(50.0)

    gain7 = delta.clip(lower=0).ewm(alpha=1/7, adjust=False).mean()
    loss7 = (-delta.clip(upper=0)).ewm(alpha=1/7, adjust=False).mean()
    rs7 = gain7 / loss7.replace(0, np.nan)
    df['RSI7'] = (100 - (100 / (1 + rs7))).fillna(50.0)

    bb_mid = df['close'].rolling(20).mean()
    bb_std = df['close'].rolling(20).std()
    df['BB_MID'] = bb_mid
    df['BB_UPPER'] = bb_mid + (2.0 * bb_std)
    df['BB_LOWER'] = bb_mid - (2.0 * bb_std)
    df['BB_WIDTH'] = ((df['BB_UPPER'] - df['BB_LOWER']) / bb_mid.replace(0, np.nan)).fillna(0.05)

    df['VOL_SMA20'] = df['volume'].rolling(20).mean().fillna(df['volume'])

    typical_price = (df['high'] + df['low'] + df['close']) / 3.0
    tp_vol = typical_price * df['volume']
    df['VWAP'] = (tp_vol.rolling(24).sum() / df['volume'].rolling(24).sum().replace(0, np.nan)).fillna(df['close'])

    prev_close = df['close'].shift(1)
    tr = pd.concat([
        df['high'] - df['low'],
        (df['high'] - prev_close).abs(),
        (df['low'] - prev_close).abs()
    ], axis=1).max(axis=1)
    df['ATR'] = tr.ewm(alpha=1/14, adjust=False).mean().fillna(df['close'] * 0.007)

    # مؤشر ADX(14) للاستراتيجية الذكية لاكتشاف حالة السوق (اتجاه vs تذبذب)
    up_move = df['high'].diff()
    down_move = -df['low'].diff()
    plus_dm = np.where((up_move > down_move) & (up_move > 0), up_move, 0.0)
    minus_dm = np.where((down_move > up_move) & (down_move > 0), down_move, 0.0)
    tr_smooth = tr.ewm(alpha=1/14, adjust=False).mean().replace(0, np.nan)
    plus_di = 100 * (pd.Series(plus_dm, index=df.index).ewm(alpha=1/14, adjust=False).mean() / tr_smooth)
    minus_di = 100 * (pd.Series(minus_dm, index=df.index).ewm(alpha=1/14, adjust=False).mean() / tr_smooth)
    dx = (100 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)).fillna(0.0)
    df['ADX'] = dx.ewm(alpha=1/14, adjust=False).mean().fillna(20.0)
    return df

@st.cache_data(ttl=120)
def fetch_ohlcv_df(symbol, timeframe, limit=120):
    if exchange is None:
        return None
    try:
        bars = exchange.fetch_ohlcv(symbol, timeframe, limit=limit)
        df = pd.DataFrame(bars, columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
        return _compute_indicators(df)
    except Exception as e:
        logger.warning(f"fetch_ohlcv_df failed for {symbol} ({timeframe}): {e}")
        return None

@st.cache_data(ttl=60)
def fetch_ohlcv_5m_df(symbol, limit=80):
    if exchange is None:
        return None
    try:
        bars = exchange.fetch_ohlcv(symbol, '5m', limit=limit)
        df = pd.DataFrame(bars, columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
        return _compute_indicators(df)
    except Exception as e:
        logger.warning(f"fetch_ohlcv_5m_df failed for {symbol}: {e}")
        return None

def get_btc_regime(df_btc_1h):
    if df_btc_1h is None or len(df_btc_1h) < 55:
        return 'NEUTRAL', 0.0
    c = float(df_btc_1h['close'].iloc[-2])
    e20 = float(df_btc_1h['EMA20'].iloc[-2])
    e50 = float(df_btc_1h['EMA50'].iloc[-2])
    if c > e20 and c > (e50 * 1.0025) and e20 >= (e50 * 0.998):
        return 'BULLISH', c
    elif c < e20 and c < e50:
        return 'BEARISH', c
    return 'NEUTRAL', c

# ==========================================
# 4. منطق الاستراتيجيات الخمس (النسخة الأصلية المتوازنة + الذكاء التلقائي)
# ==========================================
def evaluate_breakout_signal(df_15m, df_1h, btc_regime):
    if df_15m is None or df_1h is None or len(df_15m) < 40 or len(df_1h) < 55:
        return 'NONE', 0.0, "⏳ Loading Data"

    c = float(df_15m['close'].iloc[-2])
    o = float(df_15m['open'].iloc[-2])
    h = float(df_15m['high'].iloc[-2])
    l = float(df_15m['low'].iloc[-2])
    vol = float(df_15m['volume'].iloc[-2])
    vol_avg = float(df_15m['VOL_SMA20'].iloc[-2])

    box_up = float(df_15m['BB_UPPER'].iloc[-3])
    box_low = float(df_15m['BB_LOWER'].iloc[-3])
    rsi = float(df_15m['RSI'].iloc[-2])

    recent_min_width = float(df_15m['BB_WIDTH'].iloc[-9:-2].min())
    is_squeezed = recent_min_width <= 0.042

    vol_ratio = (vol / vol_avg) if vol_avg > 0 else 0.0
    candle_range = max(h - l, 1e-9)
    body_ratio = abs(c - o) / candle_range

    h1_close = float(df_1h['close'].iloc[-2])
    h1_ema20 = float(df_1h['EMA20'].iloc[-2])
    h1_ema50 = float(df_1h['EMA50'].iloc[-2])

    if not is_squeezed:
        return 'NONE', 0.0, f"😴 No Squeeze (BB {recent_min_width*100:.1f}% > 4.2%)"

    if vol_ratio < 1.25:
        return 'NONE', 0.0, f"👀 Squeezed ({recent_min_width*100:.1f}%) — Low Vol ({vol_ratio:.1f}x < 1.25x)"

    if c > box_up and c > o:
        if body_ratio < 0.48:
            return 'NONE', 0.0, f"🕯️ Weak LONG Break Body ({body_ratio*100:.0f}% < 48%)"
        if not (50 <= rsi <= 78):
            return 'NONE', 0.0, f"📊 LONG RSI Out of Range ({rsi:.1f})"
        if not (h1_close > h1_ema50 and h1_close > h1_ema20):
            return 'NONE', 0.0, "🛡️ LONG Blocked: Weak 1H Trend"
        if btc_regime == 'BEARISH':
            return 'NONE', 0.0, "🛡️ LONG Blocked: BTC Bearish"
        score = vol_ratio + body_ratio
        return 'BUY', score, f"⚡ Breakout BUY (Vol {vol_ratio:.1f}x | Body {body_ratio*100:.0f}%)"

    if c < box_low and c < o:
        if body_ratio < 0.48:
            return 'NONE', 0.0, f"🕯️ Weak Break Body ({body_ratio*100:.0f}% < 48%)"
        if not (22 <= rsi <= 54):
            return 'NONE', 0.0, f"📊 RSI Out of Range ({rsi:.1f})"
        if not (h1_close < h1_ema50 and h1_close < h1_ema20):
            return 'NONE', 0.0, "🛡️ Blocked by 1H Trend"
        if btc_regime == 'BULLISH':
            return 'NONE', 0.0, "🛡️ Blocked by BTC Bullish"
        score = vol_ratio + body_ratio
        return 'SELL', score, f"⚡ Breakout SELL (Vol {vol_ratio:.1f}x | Body {body_ratio*100:.0f}%)"

    return 'NONE', 0.0, f"👀 Vol Ready ({vol_ratio:.1f}x) — Inside Box (${box_low:.4f}–${box_up:.4f})"

def evaluate_range_signal(df_15m, df_1h, btc_regime):
    if df_15m is None or df_1h is None or len(df_15m) < 40 or len(df_1h) < 55:
        return 'NONE', 0.0, "⏳ Loading Data"

    h1_close = float(df_1h['close'].iloc[-2])
    h1_ema20 = float(df_1h['EMA20'].iloc[-2])
    h1_ema50 = float(df_1h['EMA50'].iloc[-2])

    ema_gap = abs(h1_ema20 - h1_ema50) / max(h1_ema50, 1e-9)
    strong_h1_bull = (h1_close > h1_ema50 * 1.010) and (h1_ema20 > h1_ema50) and (ema_gap > 0.014)
    strong_h1_bear = (h1_close < h1_ema50 * 0.990) and (h1_ema20 < h1_ema50) and (ema_gap > 0.014)

    if strong_h1_bull or strong_h1_bear:
        trend_txt = "Strong 1H Bull" if strong_h1_bull else "Strong 1H Bear"
        return 'NONE', 0.0, f"⏸️ Trending ({trend_txt}) — Range Mode Paused"

    c = float(df_15m['close'].iloc[-2])
    o = float(df_15m['open'].iloc[-2])
    h = float(df_15m['high'].iloc[-2])
    l = float(df_15m['low'].iloc[-2])
    prev_h = float(df_15m['high'].iloc[-3])
    prev_l = float(df_15m['low'].iloc[-3])
    rsi = float(df_15m['RSI'].iloc[-2])

    bb_up = float(df_15m['BB_UPPER'].iloc[-2])
    bb_low = float(df_15m['BB_LOWER'].iloc[-2])
    prev_bb_up = float(df_15m['BB_UPPER'].iloc[-3])
    prev_bb_low = float(df_15m['BB_LOWER'].iloc[-3])
    bb_width = float(df_15m['BB_WIDTH'].iloc[-2])

    vol = float(df_15m['volume'].iloc[-2])
    vol_avg = float(df_15m['VOL_SMA20'].iloc[-2])
    vol_ratio = (vol / vol_avg) if vol_avg > 0 else 0.0

    candle_range = max(h - l, 1e-9)
    body_ratio = abs(c - o) / candle_range

    if vol_ratio > 1.90:
        return 'NONE', 0.0, f"⚠️ High Vol Spike ({vol_ratio:.1f}x) — Avoid Fade"

    if not (0.010 <= bb_width <= 0.095):
        return 'NONE', 0.0, f"📏 Range Width Out ({bb_width*100:.1f}%)"

    touched_lower = (l <= bb_low * 1.0035) or (prev_l <= prev_bb_low * 1.0035)
    touched_upper = (h >= bb_up * 0.9965) or (prev_h >= prev_bb_up * 0.9965)

    if touched_lower and c > bb_low and c > o and body_ratio >= 0.25 and rsi <= 43:
        if btc_regime == 'BEARISH':
            return 'NONE', 0.0, "🛡️ LONG Blocked: BTC Bearish"
        score = (52.0 - rsi) + body_ratio
        return 'BUY', score, f"🔄 Range Bounce BUY (RSI {rsi:.1f} | Body {body_ratio*100:.0f}%)"

    if touched_upper and c < bb_up and c < o and body_ratio >= 0.25 and rsi >= 57:
        if btc_regime == 'BULLISH':
            return 'NONE', 0.0, "🛡️ SHORT Blocked: BTC Bullish"
        score = (rsi - 48.0) + body_ratio
        return 'SELL', score, f"🔄 Range Bounce SELL (RSI {rsi:.1f} | Body {body_ratio*100:.0f}%)"

    return 'NONE', 0.0, f"👀 Range Ready — Waiting Band Touch (${bb_low:.4f}–${bb_up:.4f})"

def evaluate_pullback_signal(df_15m, df_1h, btc_regime):
    if df_15m is None or df_1h is None or len(df_15m) < 40 or len(df_1h) < 55:
        return 'NONE', 0.0, "⏳ Loading Data"

    h1_close = float(df_1h['close'].iloc[-2])
    h1_ema20 = float(df_1h['EMA20'].iloc[-2])
    h1_ema50 = float(df_1h['EMA50'].iloc[-2])

    h1_bull = (h1_close > h1_ema50) and (h1_ema20 > h1_ema50)
    h1_bear = (h1_close < h1_ema50) and (h1_ema20 < h1_ema50)

    if not h1_bull and not h1_bear:
        return 'NONE', 0.0, "🔄 1H Sideways — Waiting Trend Pullback"

    c = float(df_15m['close'].iloc[-2])
    o = float(df_15m['open'].iloc[-2])
    h = float(df_15m['high'].iloc[-2])
    l = float(df_15m['low'].iloc[-2])
    prev_h = float(df_15m['high'].iloc[-3])
    prev_l = float(df_15m['low'].iloc[-3])

    ema20 = float(df_15m['EMA20'].iloc[-2])
    prev_ema20 = float(df_15m['EMA20'].iloc[-3])
    rsi = float(df_15m['RSI'].iloc[-2])
    vol = float(df_15m['volume'].iloc[-2])
    vol_avg = float(df_15m['VOL_SMA20'].iloc[-2])
    vol_ratio = (vol / vol_avg) if vol_avg > 0 else 0.0

    candle_range = max(h - l, 1e-9)
    body_ratio = abs(c - o) / candle_range

    if h1_bull:
        if btc_regime == 'BEARISH':
            return 'NONE', 0.0, "🛡️ LONG Blocked: BTC Bearish"
        touched_ema = (l <= ema20 * 1.002) or (prev_l <= prev_ema20 * 1.002)
        if touched_ema and c > (ema20 * 1.0005) and c > o and body_ratio >= 0.35 and vol_ratio >= 1.0 and 43 <= rsi <= 64:
            score = (65.0 - abs(rsi - 52.0)) + body_ratio
            return 'BUY', score, f"📈 EMA20 Pullback BUY (RSI {rsi:.1f} | Vol {vol_ratio:.1f}x)"
        return 'NONE', 0.0, f"👀 1H Bull — Watching Confirmed Pullback ~ ${ema20:.4f}"

    if h1_bear:
        if btc_regime == 'BULLISH':
            return 'NONE', 0.0, "🛡️ Blocked by BTC Bullish"
        touched_ema = (h >= ema20 * 0.998) or (prev_h >= prev_ema20 * 0.998)
        if touched_ema and c < (ema20 * 0.9995) and c < o and body_ratio >= 0.35 and vol_ratio >= 1.0 and 36 <= rsi <= 57:
            score = (65.0 - abs(rsi - 48.0)) + body_ratio
            return 'SELL', score, f"📉 EMA20 Pullback SELL (RSI {rsi:.1f} | Vol {vol_ratio:.1f}x)"
        return 'NONE', 0.0, f"👀 1H Bear — Watching Pullback ~ ${ema20:.4f}"

    return 'NONE', 0.0, "⏳ Waiting Pullback"

def evaluate_scalp_signal(df_5m, df_15m, btc_regime):
    if df_5m is None or df_15m is None or len(df_5m) < 40 or len(df_15m) < 55:
        return 'NONE', 0.0, "⏳ Loading 5m Data"

    m15_close = float(df_15m['close'].iloc[-2])
    m15_ema50 = float(df_15m['EMA50'].iloc[-2])

    c = float(df_5m['close'].iloc[-2])
    o = float(df_5m['open'].iloc[-2])
    h = float(df_5m['high'].iloc[-2])
    l = float(df_5m['low'].iloc[-2])
    prev_h = float(df_5m['high'].iloc[-3])
    prev_l = float(df_5m['low'].iloc[-3])

    ema21 = float(df_5m['EMA21'].iloc[-2])
    prev_ema21 = float(df_5m['EMA21'].iloc[-3])
    vwap = float(df_5m['VWAP'].iloc[-2])
    rsi7 = float(df_5m['RSI7'].iloc[-2])
    prev_rsi7 = float(df_5m['RSI7'].iloc[-3])

    vol = float(df_5m['volume'].iloc[-2])
    vol_avg = float(df_5m['VOL_SMA20'].iloc[-2])
    vol_ratio = (vol / vol_avg) if vol_avg > 0 else 0.0

    candle_range = max(h - l, 1e-9)
    body_ratio = abs(c - o) / candle_range

    if vol_ratio < 0.80:
        return 'NONE', 0.0, f"😴 Low 5m Liquidity ({vol_ratio:.1f}x)"

    support_zone = max(ema21, vwap) if abs(ema21 - vwap) / max(c, 1e-9) < 0.008 else ema21
    resist_zone = min(ema21, vwap) if abs(ema21 - vwap) / max(c, 1e-9) < 0.008 else ema21

    if m15_close > m15_ema50:
        if btc_regime == 'BEARISH':
            return 'NONE', 0.0, "🛡️ Scalp LONG Blocked: BTC Bearish"
        touched_sup = (l <= support_zone * 1.0015) or (prev_l <= prev_ema21 * 1.0015)
        oversold_dip = (rsi7 <= 48) or (prev_rsi7 <= 40)
        if touched_sup and c > ema21 and c > o and body_ratio >= 0.28 and oversold_dip:
            score = (55.0 - min(rsi7, prev_rsi7)) + body_ratio + (vol_ratio * 0.5)
            return 'BUY', score, f"🚀 5m Scalp BUY (RSI7 {rsi7:.1f} | EMA21/VWAP Bounce)"
        return 'NONE', 0.0, f"👀 15m Bull — Watching 5m Dip ~ ${support_zone:.4f} (RSI7 {rsi7:.0f})"

    if m15_close < m15_ema50:
        if btc_regime == 'BULLISH':
            return 'NONE', 0.0, "🛡️ Scalp SHORT Blocked: BTC Bullish"
        touched_res = (h >= resist_zone * 0.9985) or (prev_h >= prev_ema21 * 0.9985)
        overbought_pop = (rsi7 >= 52) or (prev_rsi7 >= 60)
        if touched_res and c < ema21 and c < o and body_ratio >= 0.28 and overbought_pop:
            score = (max(rsi7, prev_rsi7) - 45.0) + body_ratio + (vol_ratio * 0.5)
            return 'SELL', score, f"🚀 5m Scalp SELL (RSI7 {rsi7:.1f} | EMA21/VWAP Reject)"
        return 'NONE', 0.0, f"👀 15m Bear — Watching 5m Rally ~ ${resist_zone:.4f} (RSI7 {rsi7:.0f})"

    return 'NONE', 0.0, "⏳ Waiting 5m Scalp Setup"

def evaluate_smart_regime_signal(df_15m, df_1h, btc_regime):
    """
    استراتيجية ذكية تختار تلقائياً الأسلوب المناسب لحالة كل عملة:
    - ضغط تذبذب (Squeeze) -> Volatility Breakout
    - اتجاه واضح (ADX >= 20) -> Trend Pullback
    - سوق عرضي (ADX < 20) -> Range Reversion
    """
    if df_15m is None or df_1h is None or len(df_15m) < 40 or len(df_1h) < 55:
        return 'NONE', 0.0, "⏳ Loading Data"

    recent_min_width = float(df_15m['BB_WIDTH'].iloc[-9:-2].min())
    h1_adx = float(df_1h['ADX'].iloc[-2]) if 'ADX' in df_1h.columns else 20.0

    if recent_min_width <= 0.042:
        sig, score, status = evaluate_breakout_signal(df_15m, df_1h, btc_regime)
        return sig, score + 0.5, f"[Auto:Breakout] {status}"
    elif h1_adx >= 20.0:
        sig, score, status = evaluate_pullback_signal(df_15m, df_1h, btc_regime)
        return sig, score + 0.3, f"[Auto:Pullback | ADX {h1_adx:.0f}] {status}"
    else:
        sig, score, status = evaluate_range_signal(df_15m, df_1h, btc_regime)
        return sig, score, f"[Auto:Range | ADX {h1_adx:.0f}] {status}"

# ==========================================
# 5. دوال الإدارة والتحديث (النسخة الأصلية المتوازنة + تقييم الجاهزية)
# ==========================================
def format_duration(seconds):
    mins = max(0, int(seconds // 60))
    hours = mins // 60
    mins = mins % 60
    days = hours // 24
    hours = hours % 24
    if days > 0:
        return f"{days}d {hours}h {mins}m"
    elif hours > 0:
        return f"{hours}h {mins}m"
    return f"{mins} mins"

def calc_stats(state):
    closed = state['closed_trades']
    total = len(closed)
    wins = sum(1 for t in closed if t.get('net_pnl_usd', 0.0) > 0)
    losses = sum(1 for t in closed if t.get('net_pnl_usd', 0.0) < 0)
    win_rate = (wins / total * 100) if total > 0 else 0.0
    active_count = len(state['active_trades'])
    return total, wins, losses, win_rate, active_count

def _parse_trade_date(dt_str):
    if not dt_str or dt_str == "N/A":
        return None
    for fmt in ("%Y-%m-%d %I:%M:%S %p", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(dt_str.strip(), fmt).date()
        except ValueError:
            continue
    return None

def filter_closed_trades_by_date(closed_trades, start_date=None):
    if start_date is None:
        return closed_trades
    filtered = []
    for t in closed_trades:
        t_date = _parse_trade_date(t.get("close_time")) or _parse_trade_date(t.get("open_time"))
        if t_date is not None and t_date >= start_date:
            filtered.append(t)
    return filtered

def build_strategy_readiness_df(bot_data, start_date=None, target_sample=20, start_cap=20.0):
    strat_labels = {
        'breakout': "⚡ Volatility Breakout",
        'pullback': "📈 Trend Pullback",
        'range': "🔄 Range Reversion",
        'scalp': "🚀 Micro-Scalp 5m",
        'smart': "🧠 Smart Auto-Regime",
    }
    rows = []
    for strat_key in ACTIVE_STRATEGIES:
        state = bot_data.get(strat_key, {})
        raw_closed = state.get('closed_trades', [])
        closed = filter_closed_trades_by_date(raw_closed, start_date)
        total = len(closed)

        if total == 0:
            rows.append({
                "⚔️ Strategy": strat_labels[strat_key],
                "📊 Closed": 0,
                "🎯 Win Rate": "—",
                "⚖️ Profit Factor": "—",
                "💵 Avg Win / Loss": "—",
                "🚀 TP2 Hit %": "—",
                "📉 Max Loss Streak": "—",
                "🚦 Verdict": "⏳ في انتظار صفقات مغلقة",
            })
            continue

        wins_pnl = [float(t.get('net_pnl_usd', 0.0) or 0.0) for t in closed if float(t.get('net_pnl_usd', 0.0) or 0.0) > 0]
        losses_pnl = [float(t.get('net_pnl_usd', 0.0) or 0.0) for t in closed if float(t.get('net_pnl_usd', 0.0) or 0.0) < 0]

        win_rate = (len(wins_pnl) / total) * 100.0
        gross_profit = sum(wins_pnl)
        gross_loss = abs(sum(losses_pnl))

        if gross_loss > 0:
            pf_val = gross_profit / gross_loss
            pf_disp = f"{pf_val:.2f}"
        elif gross_profit > 0:
            pf_val = 99.0
            pf_disp = "∞ (No Loss)"
        else:
            pf_val = 0.0
            pf_disp = "0.00"

        avg_win = (gross_profit / len(wins_pnl)) if wins_pnl else 0.0
        avg_loss = (gross_loss / len(losses_pnl)) if losses_pnl else 0.0
        avg_wl_disp = f"+${avg_win:.2f} / -${avg_loss:.2f}"

        tp2_hits = sum(
            1 for t in closed
            if "TP2 Hit" in str(t.get('mode', '')) or "Full Target Hit" in str(t.get('mode', ''))
        )
        tp2_rate = (tp2_hits / total) * 100.0

        max_streak = 0
        curr_streak = 0
        for t in closed:
            net_v = float(t.get('net_pnl_usd', 0.0) or 0.0)
            if net_v < -0.005:
                curr_streak += 1
                if curr_streak > max_streak:
                    max_streak = curr_streak
            else:
                curr_streak = 0

        if total < target_sample:
            readiness = f"⏳ عينة التقييم ({total}/{target_sample})"
        elif pf_val >= 1.50 and max_streak <= 3:
            readiness = "🟢 المرشح الأول للتفعيل"
        elif pf_val >= 1.25:
            readiness = "🟡 أداء جيد (تحتاج متابعة)"
        else:
            readiness = "🔴 ضعيفة (تُستبعد)"

        rows.append({
            "⚔️ Strategy": strat_labels[strat_key],
            "📊 Closed": total,
            "🎯 Win Rate": f"{win_rate:.0f}%",
            "⚖️ Profit Factor": pf_disp,
            "💵 Avg Win / Loss": avg_wl_disp,
            "🚀 TP2 Hit %": f"{tp2_rate:.0f}%",
            "📉 Max Loss Streak": max_streak,
            "🚦 Verdict": readiness,
        })

    return pd.DataFrame(rows)

def _extract_weekday_from_str(dt_str):
    if not dt_str or dt_str == "N/A":
        return None
    for fmt in ("%Y-%m-%d %I:%M:%S %p", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(dt_str.strip(), fmt).strftime("%A")
        except ValueError:
            continue
    return None

def build_daily_performance_df(bot_data, start_date=None):
    stats = {
        day: {"trades": 0, "wins": 0, "losses": 0, "be": 0, "net_usd": 0.0}
        for day in DAY_ORDER
    }

    for strat_key in ACTIVE_STRATEGIES:
        state = bot_data.get(strat_key, {})
        closed = filter_closed_trades_by_date(state.get("closed_trades", []), start_date)
        for ct in closed:
            day_name = _extract_weekday_from_str(ct.get("close_time")) or _extract_weekday_from_str(ct.get("open_time"))
            if day_name not in stats:
                continue
            net_usd = float(ct.get("net_pnl_usd", 0.0) or 0.0)
            stats[day_name]["trades"] += 1
            stats[day_name]["net_usd"] += net_usd
            if net_usd > 0.005:
                stats[day_name]["wins"] += 1
            elif net_usd < -0.005:
                stats[day_name]["losses"] += 1
            else:
                stats[day_name]["be"] += 1

    rows = []
    for day in DAY_ORDER:
        d = stats[day]
        wr = (d["wins"] / d["trades"] * 100.0) if d["trades"] > 0 else 0.0
        if d["trades"] == 0:
            rating = "⏳ No Trades"
        elif d["net_usd"] > 0.25 and wr >= 60:
            rating = "🟢 Good"
        elif d["net_usd"] < -0.25 or wr < 40:
            rating = "🔴 Weak"
        else:
            rating = "🟡 Mixed"

        rows.append({
            "📅 Day": f"{DAY_ARABIC[day]} ({day[:3]})",
            "📊 Trades": d["trades"],
            "✅ W / ❌ L / 🛡️ BE": f"{d['wins']}W / {d['losses']}L / {d['be']}BE",
            "🎯 Win Rate": f"{wr:.0f}%" if d["trades"] > 0 else "—",
            "💵 Net PnL": f"{d['net_usd']:+.2f}$",
            "📌 Rating": rating,
        })

    return pd.DataFrame(rows)

def evaluate_trade_excursions(trade, df_watch, live_price):
    side = trade.get('side', 'BUY')
    entry = float(trade['entry'])
    tp1 = float(trade.get('tp1', entry * (1.011 if side == 'BUY' else 0.989)))
    tp2 = float(trade.get('tp2', trade.get('tp', entry * (1.022 if side == 'BUY' else 0.978))))
    sl = float(trade['sl'])

    open_ts_ms = float(trade.get('open_timestamp', 0.0) or 0.0) * 1000.0
    sl_upd_ms = float(trade.get('sl_updated_timestamp', open_ts_ms / 1000.0) or 0.0) * 1000.0

    tp1_reached = False
    tp2_reached = False
    sl_hit = False

    if df_watch is not None and len(df_watch) > 0 and open_ts_ms > 0:
        recent_bars = df_watch.iloc[-20:]
        for _, row in recent_bars.iterrows():
            c_open_ms = float(row['timestamp'])
            if c_open_ms < open_ts_ms:
                continue

            bar_high = float(row['high'])
            bar_low = float(row['low'])

            if side == 'BUY':
                bar_sl = (bar_low <= sl) and (c_open_ms >= sl_upd_ms)
                bar_tp1 = bar_high >= tp1
                bar_tp2 = bar_high >= tp2
            else:
                bar_sl = (bar_high >= sl) and (c_open_ms >= sl_upd_ms)
                bar_tp1 = bar_low <= tp1
                bar_tp2 = bar_low <= tp2

            if bar_tp1:
                tp1_reached = True
            if bar_tp2:
                tp2_reached = True
                break
            if bar_sl:
                sl_hit = True
                break

    if not sl_hit and not tp2_reached and live_price is not None:
        lp = float(live_price)
        if side == 'BUY':
            if lp <= sl:
                sl_hit = True
            else:
                if lp >= tp1:
                    tp1_reached = True
                if lp >= tp2:
                    tp2_reached = True
        else:
            if lp >= sl:
                sl_hit = True
            else:
                if lp <= tp1:
                    tp1_reached = True
                if lp <= tp2:
                    tp2_reached = True

    return tp1_reached, tp2_reached, sl_hit

def evaluate_smart_time_exit(trade, strat_type, live_price, df_watch, elapsed_sec):
    if live_price is None:
        return False, False, ""

    rules = STRATEGY_TIME_RULES.get(strat_type, {'tf_sec': 900, 'base_candles': 24, 'grace_candles': 8})
    tf_sec = rules['tf_sec']
    base_sec = rules['base_candles'] * tf_sec
    hard_max_sec = (rules['base_candles'] + rules['grace_candles']) * tf_sec

    if elapsed_sec < base_sec:
        return False, False, ""

    base_mins = int(base_sec // 60)
    hard_mins = int(hard_max_sec // 60)
    elapsed_mins = int(elapsed_sec // 60)

    if elapsed_sec >= hard_max_sec:
        return True, False, f"{hard_mins}m Hard Max"

    if trade.get('tp1_hit', False):
        return False, True, f"TP1 Secured (+{hard_mins - elapsed_mins}m left)"

    side = trade.get('side', 'BUY')
    entry = float(trade['entry'])
    lp = float(live_price)

    raw_move_pct = ((lp - entry) / entry) if side == 'BUY' else ((entry - lp) / entry)
    net_move_pct = raw_move_pct - OKX_ROUND_TRIP_FEE

    if net_move_pct > 0:
        return False, True, f"In Profit ({net_move_pct*100:+.2f}%)"

    is_rebounding = False
    if df_watch is not None and len(df_watch) >= 4:
        c_prev = df_watch.iloc[-3]
        c_last = df_watch.iloc[-2]
        if side == 'BUY':
            is_rebounding = (float(c_last['close']) > float(c_last['open'])) and (float(c_last['close']) > float(c_prev['close']))
        else:
            is_rebounding = (float(c_last['close']) < float(c_last['open'])) and (float(c_last['close']) < float(c_prev['close']))

    if abs(raw_move_pct) <= 0.0012 and is_rebounding:
        return False, True, f"Rebounding ({elapsed_mins}m/{hard_mins}m)"

    return True, False, f"{base_mins}m Base Max"

def update_strategy_trades(state, strat_type, live_prices, dfs_cache, default_margin, default_lev):
    changed = False
    is_scalp = (strat_type == 'scalp')
    watch_tf = '5m' if is_scalp else '15m'

    for sym, trade in list(state['active_trades'].items()):
        side = trade.get('side', 'BUY')
        margin = float(trade.get('margin', default_margin))
        lev = float(trade.get('leverage', default_lev))
        pos_size = margin * lev
        entry = float(trade['entry'])
        tp1_split = float(trade.get('tp1_split', 0.70 if is_scalp else 0.65))
        rem_split = 1.0 - tp1_split

        if trade.get('trade_closed', False):
            close_time_str = trade.get('close_time_str', now_cairo().strftime('%Y-%m-%d %I:%M:%S %p'))
            duration_str = format_duration(time.time() - trade.get('open_timestamp', time.time()))
            state['closed_trades'].append({
                'symbol': sym,
                'side': side,
                'mode': f"{trade.get('mode', 'Strategy')} ({int(lev)}x) - {trade.get('close_reason', 'Closed')}",
                'entry': entry,
                'close_price': trade.get('fixed_close_price', entry),
                'net_pnl_usd': trade.get('fixed_net_usd', 0.0),
                'final_pnl': trade.get('fixed_roi_pct', 0.0),
                'open_time': trade.get('open_time', 'N/A'),
                'close_time': close_time_str,
                'duration': duration_str
            })
            state['active_trades'].pop(sym, None)
            changed = True
            continue

        live_price = live_prices.get(sym)
        df_watch = dfs_cache.get((sym, watch_tf))
        if live_price is None and df_watch is None:
            continue

        tp1 = float(trade.get('tp1', entry * (1.011 if side == 'BUY' else 0.989)))
        tp2 = float(trade.get('tp2', trade.get('tp', entry * (1.022 if side == 'BUY' else 0.978))))

        tp1_reached, tp2_reached, sl_hit = evaluate_trade_excursions(trade, df_watch, live_price)

        # 1. حجز TP1 ونقل الاستوب لنقطة التعادل (Breakeven +0.20% لتغطية العمولة)
        if tp1_reached and not trade.get('tp1_hit', False) and not tp2_reached and not sl_hit:
            part_pos = pos_size * tp1_split
            tp1_move_pct = abs(tp1 - entry) / entry
            tp1_net = (part_pos * tp1_move_pct) - (part_pos * OKX_ROUND_TRIP_FEE)
            trade['tp1_hit'] = True
            trade['tp1_pnl_usd'] = tp1_net
            trade['tp1_pct'] = tp1_move_pct * 100.0
            trade['be_locked'] = True
            trade['sl'] = entry * 1.0020 if side == 'BUY' else entry * 0.9980
            trade['sl_updated_timestamp'] = time.time()
            logger.info(f"TP1 HIT ({strat_type}) | {sym} | {side} | Secured=${tp1_net:+.2f} | New BE SL=${trade['sl']:.4f}")
            changed = True

            if live_price is not None:
                lp = float(live_price)
                if (side == 'BUY' and lp <= trade['sl']) or (side == 'SELL' and lp >= trade['sl']):
                    sl_hit = True

        # فحص الإغلاق الزمني الذكي
        elapsed_sec = time.time() - float(trade.get('open_timestamp', time.time()))
        time_expired, _, time_exit_label = evaluate_smart_time_exit(
            trade, strat_type, live_price, df_watch, elapsed_sec
        )

        # 2. الإغلاق النهائي (TP2 أو SL/BE أو Smart Time Exit)
        if tp2_reached or sl_hit or time_expired:
            close_time_str = now_cairo().strftime('%Y-%m-%d %I:%M:%S %p')
            duration_str = format_duration(elapsed_sec)
            tp1_done = trade.get('tp1_hit', False)
            tp1_usd = float(trade.get('tp1_pnl_usd', 0.0))
            tp1_pct = float(trade.get('tp1_pct', 0.65 if is_scalp else 1.10))

            if tp2_reached and not sl_hit:
                close_p = tp2
                move_pct = abs(close_p - entry) / entry
                if tp1_done:
                    rem_pos = pos_size * rem_split
                    rem_net = (rem_pos * move_pct) - (rem_pos * OKX_ROUND_TRIP_FEE)
                    total_net = tp1_usd + rem_net
                    close_reason = f"🎯 TP1 (+{tp1_pct:.2f}%) + 🚀 TP2 Hit (+{move_pct*100:.2f}%)"
                else:
                    total_net = (pos_size * move_pct) - (pos_size * OKX_ROUND_TRIP_FEE)
                    close_reason = f"🚀 Full Target Hit (+{move_pct*100:.2f}%)"
                cooldown_mins = 15 if is_scalp else 45
            elif sl_hit:
                close_p = float(trade['sl'])
                signed_move = ((close_p - entry) / entry) if side == 'BUY' else ((entry - close_p) / entry)
                if tp1_done:
                    rem_pos = pos_size * rem_split
                    rem_net = (rem_pos * signed_move) - (rem_pos * OKX_ROUND_TRIP_FEE)
                    total_net = tp1_usd + rem_net
                    close_reason = f"🎯 TP1 Secured (+{tp1_pct:.2f}%) + 🛡️ TP2 Breakeven Exit"
                    cooldown_mins = 15 if is_scalp else 45
                else:
                    total_net = (pos_size * signed_move) - (pos_size * OKX_ROUND_TRIP_FEE)
                    if trade.get('be_locked', False):
                        close_reason = "🛡️ Breakeven Exit (Risk-Free)"
                        cooldown_mins = 15 if is_scalp else 45
                    else:
                        close_reason = f"🛑 Stop Loss Hit ({signed_move*100:.2f}%)"
                        cooldown_mins = 30 if is_scalp else 90
            else:
                close_p = float(live_price) if live_price is not None else float(df_watch['close'].iloc[-2])
                signed_move = ((close_p - entry) / entry) if side == 'BUY' else ((entry - close_p) / entry)
                if tp1_done:
                    rem_pos = pos_size * rem_split
                    rem_net = (rem_pos * signed_move) - (rem_pos * OKX_ROUND_TRIP_FEE)
                    total_net = tp1_usd + rem_net
                    close_reason = f"🎯 TP1 Secured + ⏰ Time Exit ({time_exit_label})"
                else:
                    total_net = (pos_size * signed_move) - (pos_size * OKX_ROUND_TRIP_FEE)
                    close_reason = f"⏰ Time Exit ({time_exit_label} | {signed_move*100:+.2f}%)"
                cooldown_mins = 15 if is_scalp else 45

            roi_pct = (total_net / margin) * 100.0
            state['realized_pnl'] += total_net
            state['closed_trades'].append({
                'symbol': sym,
                'side': side,
                'mode': f"{trade.get('mode', 'Strategy')} ({int(lev)}x) - {close_reason}",
                'entry': entry,
                'close_price': close_p,
                'net_pnl_usd': total_net,
                'final_pnl': roi_pct,
                'open_time': trade.get('open_time', 'N/A'),
                'close_time': close_time_str,
                'duration': duration_str
            })
            state['active_trades'].pop(sym, None)
            state['cooldowns'][sym] = time.time() + (cooldown_mins * 60)
            logger.info(f"CLOSED ({strat_type}) | {sym} | {side} | Net=${total_net:+.2f} ({roi_pct:+.1f}%) | {close_reason}")
            changed = True

    return changed

def calc_atr_levels(entry_price, atr_val, side, is_scalp=False):
    if is_scalp:
        sl_dist = min(max(atr_val * 1.2, entry_price * 0.0045), entry_price * 0.0080)
        tp1_dist = min(max(atr_val * 1.2, entry_price * 0.0065), entry_price * 0.0095)
        tp2_dist = min(max(atr_val * 2.0, entry_price * 0.0095), entry_price * 0.0150)
    else:
        # إعدادات النسخة الأصلية المتوازنة التي حققت أعلى ربحية
        sl_dist = min(max(atr_val * 1.5, entry_price * 0.0085), entry_price * 0.018)
        tp1_dist = min(max(atr_val * 1.4, entry_price * 0.0110), entry_price * 0.018)
        tp2_dist = min(max(atr_val * 2.8, entry_price * 0.0200), entry_price * 0.035)

    if side == 'BUY':
        return entry_price + tp1_dist, entry_price + tp2_dist, entry_price - sl_dist
    return entry_price - tp1_dist, entry_price - tp2_dist, entry_price + sl_dist

def scan_strategy(state, strat_type, dfs_cache, live_prices, btc_regime, margin, leverage):
    radar_rows = []
    candidates = []
    now_epoch = time.time()
    changed = False
    is_scalp = (strat_type == 'scalp')

    active_open = len(state['active_trades'])

    for sym in SYMBOLS:
        df_5m = dfs_cache.get((sym, '5m'))
        df_15m = dfs_cache.get((sym, '15m'))
        df_1h = dfs_cache.get((sym, '1h'))

        if is_scalp:
            if df_5m is None or df_15m is None:
                continue
            curr_price = float(live_prices.get(sym) or df_5m['close'].iloc[-1])
            rsi_disp = f"{float(df_5m['RSI7'].iloc[-2]):.1f} (7)"
            atr_val = float(df_5m['ATR'].iloc[-2])
            sig, score, raw_status = evaluate_scalp_signal(df_5m, df_15m, btc_regime)
            mode_label = "🚀 Micro-Scalp 5m"
        else:
            if df_15m is None or df_1h is None:
                continue
            curr_price = float(live_prices.get(sym) or df_15m['close'].iloc[-1])
            rsi_disp = f"{float(df_15m['RSI'].iloc[-2]):.1f}"
            atr_val = float(df_15m['ATR'].iloc[-2])
            if strat_type == 'breakout':
                sig, score, raw_status = evaluate_breakout_signal(df_15m, df_1h, btc_regime)
                mode_label = "⚡ Volatility Breakout"
            elif strat_type == 'range':
                sig, score, raw_status = evaluate_range_signal(df_15m, df_1h, btc_regime)
                mode_label = "🔄 Range Reversion"
            elif strat_type == 'smart':
                sig, score, raw_status = evaluate_smart_regime_signal(df_15m, df_1h, btc_regime)
                mode_label = "🧠 Smart Auto-Regime"
            else:
                sig, score, raw_status = evaluate_pullback_signal(df_15m, df_1h, btc_regime)
                mode_label = "📈 Trend Pullback"

        if sym in state['active_trades']:
            status = "🟢 Active Trade"
        elif sym in state['cooldowns'] and now_epoch < state['cooldowns'][sym]:
            rem = int((state['cooldowns'][sym] - now_epoch) // 60)
            status = f"🛌 Resting ({rem}m left)"
        elif active_open >= MAX_CONCURRENT_TRADES and sig in ['BUY', 'SELL']:
            status = f"⏸️ Max {MAX_CONCURRENT_TRADES} Trades Active ({raw_status})"
        else:
            status = raw_status

        radar_rows.append({
            "🪙 Symbol": sym,
            "💵 Price": f"${curr_price:.4f}",
            "📈 RSI": rsi_disp,
            "📏 ATR%": f"{(atr_val/curr_price)*100:.2f}%",
            "Status": status
        })

        if sym in state['active_trades']:
            continue
        if sym in state['cooldowns'] and now_epoch < state['cooldowns'][sym]:
            continue

        if sig in ['BUY', 'SELL']:
            candidates.append({
                'sym': sym,
                'fallback_price': curr_price,
                'atr': atr_val,
                'side': sig,
                'mode': mode_label,
                'rank': (score, SYMBOL_PRIORITY.get(sym, 0))
            })

    slots_left = max(0, MAX_CONCURRENT_TRADES - active_open)
    if candidates and slots_left > 0:
        candidates.sort(key=lambda x: x['rank'], reverse=True)
        for best in candidates[:slots_left]:
            exact_entry = fetch_exact_entry_price(best['sym'], best['fallback_price'])
            tp1, tp2, sl = calc_atr_levels(exact_entry, best['atr'], best['side'], is_scalp=is_scalp)
            now_str = now_cairo().strftime('%Y-%m-%d %I:%M:%S %p')
            tp1_split = 0.70 if is_scalp else 0.65

            state['active_trades'][best['sym']] = {
                'entry': exact_entry,
                'tp1': tp1,
                'tp2': tp2,
                'sl': sl,
                'atr': best['atr'],
                'mode': best['mode'],
                'side': best['side'],
                'open_time': now_str,
                'open_timestamp': time.time(),
                'tp1_hit': False,
                'tp1_pnl_usd': 0.0,
                'tp1_pct': abs(tp1 - exact_entry) / exact_entry * 100.0,
                'tp1_split': tp1_split,
                'be_locked': False,
                'trade_closed': False,
                'margin': margin,
                'leverage': leverage
            }
            logger.info(
                f"OPENED ({strat_type}) | {best['sym']} | {best['side']} | "
                f"Entry=${exact_entry:.4f} | TP1=${tp1:.4f} | TP2=${tp2:.4f} | SL=${sl:.4f}"
            )
            changed = True

    return radar_rows, changed

def render_arena_tab(state, strat_key, live_prices, radar_rows, default_margin, default_lev):
    is_scalp = (strat_key == 'scalp')
    st.markdown(f"### 🟢 Active Trades (Max {MAX_CONCURRENT_TRADES} Concurrent — Auto-Archives on Close)")
    if not state['active_trades']:
        st.info("No active trades right now. Waiting for high-probability setup...")

    for sym, trade in list(state['active_trades'].items()):
        live_price = float(live_prices.get(sym, trade['entry']))
        side = trade.get('side', 'BUY')
        margin = float(trade.get('margin', default_margin))
        lev = int(trade.get('leverage', default_lev))
        pos_size = margin * lev
        entry = float(trade['entry'])

        tp1 = float(trade.get('tp1', entry * (1.011 if side == 'BUY' else 0.989)))
        tp2 = float(trade.get('tp2', trade.get('tp', entry * (1.022 if side == 'BUY' else 0.978))))
        sl = float(trade['sl'])
        tp1_done = trade.get('tp1_hit', False)
        tp1_usd = float(trade.get('tp1_pnl_usd', 0.0))
        tp1_split = float(trade.get('tp1_split', 0.70 if is_scalp else 0.65))
        rem_split = 1.0 - tp1_split
        split_pct_label = int(tp1_split * 100)

        price_pnl_pct = ((live_price - entry) / entry * 100.0) if side == 'BUY' else ((entry - live_price) / entry * 100.0)
        if tp1_done:
            rem_pos = pos_size * rem_split
            est_net_usd = tp1_usd + (rem_pos * (price_pnl_pct / 100.0)) - (rem_pos * OKX_ROUND_TRIP_FEE)
        else:
            est_net_usd = (pos_size * (price_pnl_pct / 100.0)) - (pos_size * OKX_ROUND_TRIP_FEE)
        est_roi_pct = (est_net_usd / margin) * 100.0

        pnl_color = "#00ff00" if est_net_usd >= 0 else "#ff4b4b"
        side_badge = "🟢 LONG" if side == 'BUY' else "🔴 SHORT"
        tp1_badge = " | 🎯 TP1 Secured + 🛡️ BE" if tp1_done else ""

        elapsed_sec = time.time() - trade.get('open_timestamp', time.time())
        duration_str = format_duration(elapsed_sec)
        rules = STRATEGY_TIME_RULES.get(strat_key, {'tf_sec': 900, 'base_candles': 24, 'grace_candles': 8})
        base_sec = rules['base_candles'] * rules['tf_sec']
        hard_sec = (rules['base_candles'] + rules['grace_candles']) * rules['tf_sec']

        if elapsed_sec >= base_sec:
            time_limit_txt = f" / {format_duration(hard_sec)} Hard Max (✨ Grace Extended)"
        else:
            time_limit_txt = f" / {format_duration(base_sec)} Base (+{format_duration(rules['grace_candles'] * rules['tf_sec'])} Grace)"

        tp1_pct_disp = abs(tp1 - entry) / entry * 100.0
        tp2_pct_disp = abs(tp2 - entry) / entry * 100.0

        header = f"{sym} | {side_badge} ({lev}x){tp1_badge} | Net: ${est_net_usd:+.2f} ({est_roi_pct:+.1f}%)"

        with st.expander(header, expanded=True):
            st.markdown(f"""
            - **Side:** {side_badge} | **Margin:** ${margin:.2f} × **{lev}x** = **${pos_size:.2f}**
            - **Entry:** ${entry:.4f} | **Live:** ${live_price:.4f}
            - **Net PnL (After 0.10% Fee):** <span style='color:{pnl_color}'><b>${est_net_usd:+.2f} ({est_roi_pct:+.1f}% ROI)</b></span>
            - **🕒 Opened (Cairo):** {trade.get('open_time', 'N/A')} | **⏳ Duration:** {duration_str}{time_limit_txt}
            - **🎯 TP1 ({split_pct_label}% + BE | +{tp1_pct_disp:.2f}%):** ${tp1:.4f} {'✅ Hit' if tp1_done else ''}
            - **🚀 TP2 (Full Target | +{tp2_pct_disp:.2f}%):** ${tp2:.4f}
            - <span style='color:#ff4b4b'>**🛑 Stop Loss:** ${sl:.4f}</span>
            """, unsafe_allow_html=True)

            if st.button(f"Close {sym} Manually", key=f"arch_{strat_key}_{sym}"):
                close_time_str = now_cairo().strftime('%Y-%m-%d %I:%M:%S %p')
                state['realized_pnl'] += est_net_usd
                state['closed_trades'].append({
                    'symbol': sym,
                    'side': side,
                    'mode': f"{trade['mode']} ({lev}x) - Manual Close",
                    'entry': entry,
                    'close_price': live_price,
                    'net_pnl_usd': est_net_usd,
                    'final_pnl': est_roi_pct,
                    'open_time': trade.get('open_time', 'N/A'),
                    'close_time': close_time_str,
                    'duration': duration_str
                })
                state['cooldowns'][sym] = time.time() + (15 * 60 if is_scalp else 45 * 60)
                state['active_trades'].pop(sym, None)
                save_data()
                st.rerun()

    st.markdown("---")
    st.markdown("### 📁 Closed Trades History")
    if not state['closed_trades']:
        st.info("No closed trades in archive yet.")
    else:
        for idx, ct in enumerate(reversed(list(state['closed_trades']))):
            orig_idx = len(state['closed_trades']) - 1 - idx
            net_usd = ct.get('net_pnl_usd', 0.0)
            c_color = "#00ff00" if net_usd >= 0 else "#ff4b4b"
            with st.expander(f"Closed: {ct['symbol']} | {ct['side']} | Net: ${net_usd:+.2f} ({ct['final_pnl']:+.1f}%)"):
                st.markdown(f"""
                - **Mode:** {ct['mode']}
                - **Entry:** ${ct['entry']:.4f} → **Close:** ${ct['close_price']:.4f}
                - **Net PnL:** <span style='color:{c_color}'><b>${net_usd:+.2f} ({ct['final_pnl']:+.1f}% ROI)</b></span>
                - **📥 Opened:** {ct['open_time']} | **📤 Closed:** {ct['close_time']} ({ct['duration']})
                """, unsafe_allow_html=True)
                if st.button("Delete Record", key=f"del_{strat_key}_{orig_idx}"):
                    state['closed_trades'].pop(orig_idx)
                    save_data()
                    st.rerun()

    st.markdown("---")
    st.markdown("### 📡 Strategy Radar")
    st.dataframe(radar_rows, use_container_width=True, hide_index=True)

# ==========================================
# 6. الشريط الجانبي (Sidebar)
# ==========================================
st.sidebar.markdown("### 🧪 Paper Trading Mode (No API Keys)")
st.sidebar.info("🔒 وضع تجريبي آمن 100%: يسحب أسعار OKX الحية للمحاكاة فقط دون أي اتصال بحسابك الحقيقي.")

if is_cloud_configured():
    if st.session_state.get('cloud_sync_error'):
        st.sidebar.warning(f"⚠️ Cloud Sync Issue: {st.session_state['cloud_sync_error']}")
    else:
        sync_t = st.session_state.get('last_cloud_sync') or "Ready"
        st.sidebar.success(f"☁️ Cloud Memory: Synced ({sync_t})")

if st.sidebar.button("☁️ Force Cloud Sync Now"):
    save_data()
    st.rerun()

st.sidebar.caption("📏 Balanced ATR (14): SL (1.5x) + TP1 (1.4x) + BE (+0.20%) + TP2 (2.8x)")
st.sidebar.caption("⏰ Smart Candle Time-Exit: 60m+20m (5m) | 6h+2h (15m)")
st.sidebar.caption("🕯️ Wick-Aware SL/TP + Live Ticker Entry + 0.10% Fee")

trade_margin = st.sidebar.number_input("Margin / Trade ($):", min_value=1.0, value=5.0, step=0.5)
trade_leverage = st.sidebar.slider("Leverage (x):", min_value=1, max_value=20, value=5)

st.sidebar.markdown("---")
start_cap = st.sidebar.number_input("Starting Capital per Strategy ($):", min_value=5.0, value=20.0, step=1.0)

st.sidebar.markdown("---")
st.sidebar.markdown("### 📅 فلتر تقييم المقارنة")
use_date_filter = st.sidebar.checkbox("تفعيل فلتر تاريخ البداية (فصل القديم)", value=True)
eval_start_date = st.sidebar.date_input(
    "تاريخ بداية التقييم:",
    value=now_cairo().date(),
    disabled=not use_date_filter
)
target_sample_size = st.sidebar.number_input("عدد الصفقات المطلوب للحكم:", min_value=5, max_value=100, value=20, step=5)
active_filter_date = eval_start_date if use_date_filter else None

st.sidebar.markdown("---")
if st.sidebar.button("🔄 Reset All Strategies ($20 Each)"):
    archived_file = archive_and_reset_log()
    st.session_state.bot_data = get_default_data(start_cap)
    save_data()
    if archived_file:
        st.sidebar.success(f"Reset complete! Old log archived to: `{archived_file}`")
    else:
        st.sidebar.success("All 5 strategies reset to equal starting capital!")
    st.rerun()

# ==========================================
# 7. لوحة التحكم الحية والمقارنة المباشرة
# ==========================================
@st.fragment(run_every=15)
def live_arena_dashboard():
    col_btn, col_time = st.columns([1, 2])
    with col_btn:
        if st.button("🔄 Force Update Now"):
            st.rerun()
    with col_time:
        st.caption(f"🕒 Cairo Time: {now_cairo().strftime('%I:%M:%S %p')} (Auto-refreshes every 15s)")

    bo_state = st.session_state.bot_data['breakout']
    pb_state = st.session_state.bot_data['pullback']
    rng_state = st.session_state.bot_data['range']
    sc_state = st.session_state.bot_data['scalp']
    sm_state = st.session_state.bot_data['smart']

    df_btc_1h = fetch_ohlcv_df('BTC/USDT:USDT', '1h', limit=80)
    btc_regime, btc_price = get_btc_regime(df_btc_1h)
    btc_badge = "🟢 BULLISH" if btc_regime == 'BULLISH' else ("🔴 BEARISH" if btc_regime == 'BEARISH' else "🟡 NEUTRAL")
    st.info(f"🛡️ **BTC Futures Guard (1H):** BTC is **{btc_badge}** (${btc_price:,.1f}) — 5 Paper Strategies Running Side-by-Side.")

    needed_syms = list(
        set(SYMBOLS)
        | set(bo_state['active_trades'].keys())
        | set(pb_state['active_trades'].keys())
        | set(rng_state['active_trades'].keys())
        | set(sc_state['active_trades'].keys())
        | set(sm_state['active_trades'].keys())
    )
    live_prices = fetch_live_prices_map(needed_syms)

    dfs_cache = {}
    for sym in SYMBOLS:
        dfs_cache[(sym, '5m')] = fetch_ohlcv_5m_df(sym, limit=80)
        dfs_cache[(sym, '15m')] = fetch_ohlcv_df(sym, '15m', limit=80)
        dfs_cache[(sym, '1h')] = fetch_ohlcv_df(sym, '1h', limit=80)

    c1 = update_strategy_trades(bo_state, 'breakout', live_prices, dfs_cache, trade_margin, trade_leverage)
    c2 = update_strategy_trades(pb_state, 'pullback', live_prices, dfs_cache, trade_margin, trade_leverage)
    c3 = update_strategy_trades(rng_state, 'range', live_prices, dfs_cache, trade_margin, trade_leverage)
    c4 = update_strategy_trades(sc_state, 'scalp', live_prices, dfs_cache, trade_margin, trade_leverage)
    c5 = update_strategy_trades(sm_state, 'smart', live_prices, dfs_cache, trade_margin, trade_leverage)

    bo_radar, s1 = scan_strategy(bo_state, 'breakout', dfs_cache, live_prices, btc_regime, trade_margin, trade_leverage)
    pb_radar, s2 = scan_strategy(pb_state, 'pullback', dfs_cache, live_prices, btc_regime, trade_margin, trade_leverage)
    rng_radar, s3 = scan_strategy(rng_state, 'range', dfs_cache, live_prices, btc_regime, trade_margin, trade_leverage)
    sc_radar, s4 = scan_strategy(sc_state, 'scalp', dfs_cache, live_prices, btc_regime, trade_margin, trade_leverage)
    sm_radar, s5 = scan_strategy(sm_state, 'smart', dfs_cache, live_prices, btc_regime, trade_margin, trade_leverage)

    if any([c1, c2, c3, c4, c5, s1, s2, s3, s4, s5]):
        save_data()

    bo_tot, bo_win, bo_loss, bo_wr, bo_act = calc_stats(bo_state)
    pb_tot, pb_win, pb_loss, pb_wr, pb_act = calc_stats(pb_state)
    rng_tot, rng_win, rng_loss, rng_wr, rng_act = calc_stats(rng_state)
    sc_tot, sc_win, sc_loss, sc_wr, sc_act = calc_stats(sc_state)
    sm_tot, sm_win, sm_loss, sm_wr, sm_act = calc_stats(sm_state)

    bo_bal = bo_state['realized_pnl']
    pb_bal = pb_state['realized_pnl']
    rng_bal = rng_state['realized_pnl']
    sc_bal = sc_state['realized_pnl']
    sm_bal = sm_state['realized_pnl']

    bo_net = bo_bal - start_cap
    pb_net = pb_bal - start_cap
    rng_net = rng_bal - start_cap
    sc_net = sc_bal - start_cap
    sm_net = sm_bal - start_cap

    max_bal = max(bo_bal, pb_bal, rng_bal, sc_bal, sm_bal)
    bo_crown = " 🏆" if (bo_bal == max_bal and bo_bal > start_cap) else ""
    pb_crown = " 🏆" if (pb_bal == max_bal and pb_bal > start_cap) else ""
    rng_crown = " 🏆" if (rng_bal == max_bal and rng_bal > start_cap) else ""
    sc_crown = " 🏆" if (sc_bal == max_bal and sc_bal > start_cap) else ""
    sm_crown = " 🏆" if (sm_bal == max_bal and sm_bal > start_cap) else ""

    st.markdown("### 📊 Live Paper Scoreboard (5 Strategies Comparison)")
    col1, col2, col3, col4, col5 = st.columns(5)
    cards = [
        (col1, f"⚡ 1. Breakout{bo_crown}", bo_bal, bo_net, bo_act, bo_tot, bo_win, bo_loss, bo_wr, "#f39c12"),
        (col2, f"📈 2. Pullback{pb_crown}", pb_bal, pb_net, pb_act, pb_tot, pb_win, pb_loss, pb_wr, "#2ecc71"),
        (col3, f"🔄 3. Range{rng_crown}", rng_bal, rng_net, rng_act, rng_tot, rng_win, rng_loss, rng_wr, "#9b59b6"),
        (col4, f"🚀 4. Scalp 5m{sc_crown}", sc_bal, sc_net, sc_act, sc_tot, sc_win, sc_loss, sc_wr, "#00d2ff"),
        (col5, f"🧠 5. Smart Auto{sm_crown}", sm_bal, sm_net, sm_act, sm_tot, sm_win, sm_loss, sm_wr, "#ff6b81"),
    ]
    for col_obj, title_txt, bal_v, net_v, act_v, tot_v, win_v, loss_v, wr_v, border_c in cards:
        with col_obj:
            v_col = "#00ff00" if net_v >= 0 else "#ff4b4b"
            st.markdown(
                f"<div style='padding:12px; border-radius:10px; background-color:#1e2129; color:#ffffff; border-left: 5px solid {border_c};'>"
                f"<b style='font-size:13px;'>{title_txt}</b><br>"
                f"<span style='font-size:22px; color:{v_col}; font-weight:bold;'>${bal_v:.2f}</span> "
                f"<span style='color:{v_col}; font-size:12px;'>({net_v:+.2f}$)</span><br>"
                f"<span style='color:#e2e8f0; font-size:11px;'>Act: <b>{act_v}/{MAX_CONCURRENT_TRADES}</b> | Cls: <b>{tot_v}</b> ({win_v}W/{loss_v}L) | WR: <b>{wr_v:.0f}%</b></span>"
                f"</div>",
                unsafe_allow_html=True
            )

    filter_badge = f" (من تاريخ {active_filter_date})" if active_filter_date else " (كل التاريخ)"

    st.markdown("---")
    st.markdown(f"### 🏆 Strategy Comparison & Winner Verdict{filter_badge}")
    readiness_df = build_strategy_readiness_df(
        st.session_state.bot_data,
        start_date=active_filter_date,
        target_sample=target_sample_size,
        start_cap=start_cap
    )
    st.dataframe(readiness_df, use_container_width=True, hide_index=True)

    st.markdown("---")
    tab1, tab2, tab3, tab4, tab5 = st.tabs([
        f"⚡ Breakout (${bo_bal:.2f})",
        f"📈 Pullback (${pb_bal:.2f})",
        f"🔄 Range (${rng_bal:.2f})",
        f"🚀 Scalp 5m (${sc_bal:.2f})",
        f"🧠 Smart Auto (${sm_bal:.2f})"
    ])

    with tab1:
        render_arena_tab(bo_state, 'breakout', live_prices, bo_radar, trade_margin, trade_leverage)
    with tab2:
        render_arena_tab(pb_state, 'pullback', live_prices, pb_radar, trade_margin, trade_leverage)
    with tab3:
        render_arena_tab(rng_state, 'range', live_prices, rng_radar, trade_margin, trade_leverage)
    with tab4:
        render_arena_tab(sc_state, 'scalp', live_prices, sc_radar, trade_margin, trade_leverage)
    with tab5:
        render_arena_tab(sm_state, 'smart', live_prices, sm_radar, trade_margin, trade_leverage)

    st.markdown("---")
    st.markdown(f"### 📅 Daily Performance Tracker{filter_badge}")
    daily_df = build_daily_performance_df(st.session_state.bot_data, start_date=active_filter_date)
    st.dataframe(daily_df, use_container_width=True, hide_index=True)

live_arena_dashboard()
