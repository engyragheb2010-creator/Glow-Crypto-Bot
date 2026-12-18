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


def now_utc():
    return datetime.now(timezone.utc)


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

    logger.info(f"=== NEW V2 8-STRATEGY PAPER ARENA STARTED (Previous log archived to: {archived_path or 'None'}) ===")
    return archived_path


def archive_data_snapshot(data_dict):
    try:
        os.makedirs(ARCHIVE_DIR, exist_ok=True)
        ts_tag = now_cairo().strftime("%Y-%m-%d_%H-%M-%S")
        snap_path = os.path.join(ARCHIVE_DIR, f"trades_data_archive_{ts_tag}.json")
        with open(snap_path, "w", encoding="utf-8") as f:
            json.dump(data_dict, f, ensure_ascii=False, indent=4)
        logger.info(f"Data snapshot archived to: {snap_path}")
        return snap_path
    except Exception as e:
        logger.warning(f"Data archive warning: {e}")
        return None


# ==========================================
# 1. إعدادات الشاشة والربط السحابي (JSONBin)
# ==========================================
st.set_page_config(page_title="8-Strategy Crypto Arena v2 (OKX Futures)", layout="wide")
st.title("⚔️ Sniper Bot — 8-Strategy Smart Paper Arena v2 (OKX Futures)")


def _get_config_value(key_name, default=""):
    val = os.getenv(key_name)
    if val:
        return val
    try:
        return st.secrets.get(key_name, default)
    except Exception:
        return default


# يتم قراءة JSONBIN_BIN_ID و JSONBIN_API_KEY من متغيرات البيئة أو من .streamlit/secrets.toml
JSONBIN_BIN_ID ="6b02bc93ffd5d16053d55d5d" 
JSONBIN_API_KEY ="$2a$10$Y2gG93ZSPm0TetpeSZzUJOjJejPRL42P17olP0s3edOSXMlmWCkFi" 


# ==========================================
# 2. إعدادات العملات والعمولة وإدارة المخاطر والذاكرة (وضع تجريبي)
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

ACTIVE_STRATEGIES = [
    'breakout',
    'pullback',
    'range',
    'scalp',
    'smart',
    'supertrend',
    'session',
    'extreme'
]
ALL_KNOWN_KEYS = ['breakout', 'smc', 'range', 'pullback', 'scalp', 'smart', 'supertrend', 'session', 'extreme']

DATA_FILE = 'trades_data_arena.json'
OKX_ROUND_TRIP_FEE = 0.0015  # 0.15% عمولة دخول وخروج متحفظة شاملة هامش الانزلاق السعري
MAX_CONCURRENT_TRADES = 2    # حد أقصى صفقتين مفتوحتين لكل استراتيجية
DAILY_MAX_LOSS_PCT = 0.025   # 2.5% أقصى خسارة يومية لكل استراتيجية (مثلاً -$0.50 من $20)
DAILY_MAX_CONSEC_SL = 2      # قفل باقي يوم UTC بعد ضرب ستوبين (SL) متتاليين

STRATEGY_TIME_RULES = {
    'scalp':      {'tf_sec': 900, 'base_candles': 8,  'grace_candles': 4},  # 120m + 60m = 180m (15m)
    'breakout':   {'tf_sec': 900, 'base_candles': 24, 'grace_candles': 8},  # 6h + 2h
    'pullback':   {'tf_sec': 900, 'base_candles': 24, 'grace_candles': 8},  # 6h + 2h
    'range':      {'tf_sec': 900, 'base_candles': 24, 'grace_candles': 8},  # 6h + 2h
    'smart':      {'tf_sec': 900, 'base_candles': 24, 'grace_candles': 8},  # 6h + 2h
    'supertrend': {'tf_sec': 900, 'base_candles': 32, 'grace_candles': 8},  # 8h + 2h (ركوب الموجات)
    'session':    {'tf_sec': 900, 'base_candles': 20, 'grace_candles': 6},  # 5h + 1.5h
    'extreme':    {'tf_sec': 900, 'base_candles': 16, 'grace_candles': 4},  # 4h + 1h (ارتداد سريع)
}
# توافق عكسي مع أي صفقة Micro-Scalp 5m لا تزال مفتوحة من الجولة v1
LEGACY_SCALP_5M_RULE = {'tf_sec': 300, 'base_candles': 12, 'grace_candles': 4}  # 60m + 20m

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

STRAT_SHORT_LABELS = {
    'breakout':   "Breakout",
    'pullback':   "Pullback",
    'range':      "Range",
    'scalp':      "Scalp 15m",
    'smart':      "Smart",
    'supertrend': "Supertrend",
    'session':    "Session",
    'extreme':    "Extreme",
}


def is_legacy_5m_trade(strat_type, trade):
    return strat_type == 'scalp' and isinstance(trade, dict) and ('5m' in str(trade.get('mode', '')))


def get_trade_time_rule(strat_type, trade=None):
    if is_legacy_5m_trade(strat_type, trade):
        return LEGACY_SCALP_5M_RULE
    return STRATEGY_TIME_RULES.get(strat_type, {'tf_sec': 900, 'base_candles': 24, 'grace_candles': 8})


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
                        tr['tp1_split'] = 0.70 if strat_key == 'range' else 0.50
                    if 'be_locked' not in tr:
                        tr['be_locked'] = bool(tr.get('tp1_hit', False))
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
if 'last_successful_scan' not in st.session_state:
    st.session_state['last_successful_scan'] = None
if 'last_successful_scan_ts' not in st.session_state:
    st.session_state['last_successful_scan_ts'] = 0.0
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


def _compute_supertrend(df, period=10, multiplier=3.0):
    high = df['high'].values
    low = df['low'].values
    close = df['close'].values
    n = len(df)

    prev_c = np.roll(close, 1)
    prev_c[0] = close[0]
    tr = np.maximum(high - low, np.maximum(np.abs(high - prev_c), np.abs(low - prev_c)))
    atr = pd.Series(tr).ewm(alpha=1 / period, adjust=False).mean().values

    hl2 = (high + low) / 2.0
    basic_ub = hl2 + (multiplier * atr)
    basic_lb = hl2 - (multiplier * atr)

    final_ub = np.copy(basic_ub)
    final_lb = np.copy(basic_lb)
    st_dir = np.ones(n, dtype=int)

    for i in range(1, n):
        if basic_ub[i] < final_ub[i - 1] or close[i - 1] > final_ub[i - 1]:
            final_ub[i] = basic_ub[i]
        else:
            final_ub[i] = final_ub[i - 1]

        if basic_lb[i] > final_lb[i - 1] or close[i - 1] < final_lb[i - 1]:
            final_lb[i] = basic_lb[i]
        else:
            final_lb[i] = final_lb[i - 1]

        if st_dir[i - 1] == 1:
            st_dir[i] = -1 if close[i] < final_lb[i] else 1
        else:
            st_dir[i] = 1 if close[i] > final_ub[i] else -1

    df['ST_DIR'] = st_dir
    df['ST_LINE'] = np.where(st_dir == 1, final_lb, final_ub)
    return df


def _compute_indicators(df):
    for col in ['open', 'high', 'low', 'close', 'volume']:
        df[col] = pd.to_numeric(df[col], errors='coerce')

    df['EMA20'] = df['close'].ewm(span=20, adjust=False).mean()
    df['EMA21'] = df['close'].ewm(span=21, adjust=False).mean()
    df['EMA50'] = df['close'].ewm(span=50, adjust=False).mean()
    df['EMA200'] = df['close'].ewm(span=200, adjust=False).mean()

    delta = df['close'].diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / 14, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1 / 14, adjust=False).mean()
    rs = gain / loss.replace(0, np.nan)
    df['RSI'] = (100 - (100 / (1 + rs))).fillna(50.0)

    gain7 = delta.clip(lower=0).ewm(alpha=1 / 7, adjust=False).mean()
    loss7 = (-delta.clip(upper=0)).ewm(alpha=1 / 7, adjust=False).mean()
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
    df['ATR'] = tr.ewm(alpha=1 / 14, adjust=False).mean().fillna(df['close'] * 0.007)

    # مؤشر ADX(14)
    up_move = df['high'].diff()
    down_move = -df['low'].diff()
    plus_dm = np.where((up_move > down_move) & (up_move > 0), up_move, 0.0)
    minus_dm = np.where((down_move > up_move) & (down_move > 0), down_move, 0.0)
    tr_smooth = tr.ewm(alpha=1 / 14, adjust=False).mean().replace(0, np.nan)
    plus_di = 100 * (pd.Series(plus_dm, index=df.index).ewm(alpha=1 / 14, adjust=False).mean() / tr_smooth)
    minus_di = 100 * (pd.Series(minus_dm, index=df.index).ewm(alpha=1 / 14, adjust=False).mean() / tr_smooth)
    dx = (100 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)).fillna(0.0)
    df['ADX'] = dx.ewm(alpha=1 / 14, adjust=False).mean().fillna(20.0)

    # مؤشر Supertrend(10, 3.0)
    df = _compute_supertrend(df, period=10, multiplier=3.0)
    return df


@st.cache_data(ttl=45)
def fetch_ohlcv_df(symbol, timeframe, limit=220):
    if exchange is None:
        return None
    try:
        bars = exchange.fetch_ohlcv(symbol, timeframe, limit=limit)
        df = pd.DataFrame(bars, columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
        return _compute_indicators(df)
    except Exception as e:
        logger.warning(f"fetch_ohlcv_df failed for {symbol} ({timeframe}): {e}")
        return None


@st.cache_data(ttl=45)
def fetch_ohlcv_5m_df(symbol, limit=120):
    """مُحتفظ بها فقط لمراقبة أي صفقة Micro-Scalp 5m قديمة لا تزال مفتوحة من الجولة v1."""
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
    if c > e20 and c > (e50 * 1.0020) and e20 >= (e50 * 0.9985):
        return 'BULLISH', c
    elif c < e20 and c < (e50 * 0.9980) and e20 <= (e50 * 1.0015):
        return 'BEARISH', c
    return 'NEUTRAL', c


# ==========================================
# 4. منطق الاستراتيجيات الثمانية (الشموع المغلقة فقط iloc[-2])
# ==========================================
def evaluate_breakout_signal(df_15m, df_1h, btc_regime):
    if df_15m is None or df_1h is None or len(df_15m) < 40 or len(df_1h) < 55:
        return 'NONE', 0.0, "⏳ Loading Data"

    utc_hour = now_utc().hour
    if 21 <= utc_hour <= 23:
        return 'NONE', 0.0, f"🌙 Low-Liquidity Window ({utc_hour:02d}:00 UTC) — Breakout Paused"

    h1_adx = float(df_1h['ADX'].iloc[-2]) if 'ADX' in df_1h.columns else 20.0
    prev_h1_adx = float(df_1h['ADX'].iloc[-3]) if 'ADX' in df_1h.columns else h1_adx
    if h1_adx < 18.0 and h1_adx <= prev_h1_adx:
        return 'NONE', 0.0, f"😴 Flat Momentum (1H ADX {h1_adx:.1f}) — Waiting Expansion"

    c = float(df_15m['close'].iloc[-2])
    o = float(df_15m['open'].iloc[-2])
    h = float(df_15m['high'].iloc[-2])
    l = float(df_15m['low'].iloc[-2])
    vol = float(df_15m['volume'].iloc[-2])
    vol_avg = float(df_15m['VOL_SMA20'].iloc[-2])

    box_up = max(float(df_15m['BB_UPPER'].iloc[-3]), float(df_15m['high'].iloc[-10:-2].max()))
    box_low = min(float(df_15m['BB_LOWER'].iloc[-3]), float(df_15m['low'].iloc[-10:-2].min()))
    rsi = float(df_15m['RSI'].iloc[-2])

    recent_min_width = float(df_15m['BB_WIDTH'].iloc[-9:-2].min())
    is_squeezed = recent_min_width <= 0.045

    vol_ratio = (vol / vol_avg) if vol_avg > 0 else 0.0
    candle_range = max(h - l, 1e-9)
    body_ratio = abs(c - o) / candle_range

    h1_close = float(df_1h['close'].iloc[-2])
    h1_ema20 = float(df_1h['EMA20'].iloc[-2])
    h1_ema50 = float(df_1h['EMA50'].iloc[-2])

    if not is_squeezed:
        return 'NONE', 0.0, f"😴 No Squeeze (BB {recent_min_width*100:.1f}% > 4.5%)"

    if vol_ratio < 1.45:
        return 'NONE', 0.0, f"👀 Squeezed ({recent_min_width*100:.1f}%) — Low Vol ({vol_ratio:.1f}x < 1.45x)"

    if c > box_up and c > o:
        if body_ratio < 0.48:
            return 'NONE', 0.0, f"🕯️ Weak LONG Break Body ({body_ratio*100:.0f}% < 48%)"
        if not (50 <= rsi <= 78):
            return 'NONE', 0.0, f"📊 LONG RSI Out of Range ({rsi:.1f})"
        if not (h1_close > h1_ema50 and h1_close > h1_ema20):
            return 'NONE', 0.0, "🛡️ LONG Blocked: Weak 1H Trend"
        if btc_regime == 'BEARISH':
            return 'NONE', 0.0, "🛡️ LONG Blocked: BTC Bearish"
        score = vol_ratio + body_ratio + (h1_adx / 25.0)
        return 'BUY', score, f"⚡ Breakout BUY (Vol {vol_ratio:.1f}x | ADX {h1_adx:.0f})"

    if c < box_low and c < o:
        if body_ratio < 0.48:
            return 'NONE', 0.0, f"🕯️ Weak Break Body ({body_ratio*100:.0f}% < 48%)"
        if not (22 <= rsi <= 50):
            return 'NONE', 0.0, f"📊 RSI Out of Range ({rsi:.1f})"
        if not (h1_close < h1_ema50 and h1_close < h1_ema20):
            return 'NONE', 0.0, "🛡️ Blocked by 1H Trend"
        if btc_regime == 'BULLISH':
            return 'NONE', 0.0, "🛡️ Blocked by BTC Bullish"
        score = vol_ratio + body_ratio + (h1_adx / 25.0)
        return 'SELL', score, f"⚡ Breakout SELL (Vol {vol_ratio:.1f}x | ADX {h1_adx:.0f})"

    return 'NONE', 0.0, f"👀 Vol Ready ({vol_ratio:.1f}x) — Inside Box (${box_low:.4f}–${box_up:.4f})"


# --- الاستراتيجية 3: Range Reversion (v2: فلتر ADX <= 20.5 + حارس عكس اتجاه 1H EMA السريع) ---
def evaluate_range_signal(df_15m, df_1h, btc_regime):
    if df_15m is None or df_1h is None or len(df_15m) < 40 or len(df_1h) < 55:
        return 'NONE', 0.0, "⏳ Loading Data"

    h1_adx = float(df_1h['ADX'].iloc[-2]) if 'ADX' in df_1h.columns else 20.0
    if h1_adx > 20.5:
        return 'NONE', 0.0, f"⏸️ Trend Active (1H ADX {h1_adx:.1f} > 20.5) — Range Paused"

    h1_close = float(df_1h['close'].iloc[-2])
    h1_ema20 = float(df_1h['EMA20'].iloc[-2])
    h1_ema50 = float(df_1h['EMA50'].iloc[-2])

    coin_h1_bull = (
        (h1_close > h1_ema20 and h1_ema20 > h1_ema50)
        or (h1_close > h1_ema20 * 1.004 and h1_close > h1_ema50 * 1.004)
    )
    coin_h1_bear = (
        (h1_close < h1_ema20 and h1_ema20 < h1_ema50)
        or (h1_close < h1_ema20 * 0.996 and h1_close < h1_ema50 * 0.996)
    )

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
        if coin_h1_bear:
            return 'NONE', 0.0, "🛡️ LONG Blocked: 1H Coin Downtrend"
        if btc_regime == 'BEARISH':
            return 'NONE', 0.0, "🛡️ LONG Blocked: BTC Bearish"
        score = (52.0 - rsi) + body_ratio
        return 'BUY', score, f"🔄 Range Bounce BUY (RSI {rsi:.1f} | ADX {h1_adx:.0f})"

    if touched_upper and c < bb_up and c < o and body_ratio >= 0.25 and rsi >= 57:
        if coin_h1_bull:
            return 'NONE', 0.0, "🛡️ SHORT Blocked: 1H Coin Uptrend"
        if btc_regime == 'BULLISH':
            return 'NONE', 0.0, "🛡️ SHORT Blocked: BTC Bullish"
        score = (rsi - 48.0) + body_ratio
        return 'SELL', score, f"🔄 Range Bounce SELL (RSI {rsi:.1f} | ADX {h1_adx:.0f})"

    return 'NONE', 0.0, f"👀 Range Ready (ADX {h1_adx:.0f}) — Waiting Band Touch (${bb_low:.4f}–${bb_up:.4f})"


def evaluate_pullback_signal(df_15m, df_1h, btc_regime):
    if df_15m is None or df_1h is None or len(df_15m) < 40 or len(df_1h) < 55:
        return 'NONE', 0.0, "⏳ Loading Data"

    utc_hour = now_utc().hour
    if 21 <= utc_hour <= 23:
        return 'NONE', 0.0, f"🌙 Low-Liquidity Window ({utc_hour:02d}:00 UTC) — Pullback Paused"

    h1_adx = float(df_1h['ADX'].iloc[-2]) if 'ADX' in df_1h.columns else 20.0
    if h1_adx < 19.0:
        return 'NONE', 0.0, f"😴 Weak 1H Trend (ADX {h1_adx:.1f} < 19) — Waiting Strength"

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
        touched_ema = (l <= ema20 * 1.003) or (prev_l <= prev_ema20 * 1.003)
        if touched_ema and c > (ema20 * 1.0003) and c > o and body_ratio >= 0.32 and vol_ratio >= 0.80 and 42 <= rsi <= 65:
            score = (65.0 - abs(rsi - 52.0)) + body_ratio
            return 'BUY', score, f"📈 EMA20 Pullback BUY (RSI {rsi:.1f} | Vol {vol_ratio:.1f}x)"
        return 'NONE', 0.0, f"👀 1H Bull — Watching Confirmed Pullback ~ ${ema20:.4f}"

    if h1_bear:
        if btc_regime == 'BULLISH':
            return 'NONE', 0.0, "🛡️ Blocked by BTC Bullish"
        touched_ema = (h >= ema20 * 0.997) or (prev_h >= prev_ema20 * 0.997)
        if touched_ema and c < (ema20 * 0.9997) and c < o and body_ratio >= 0.32 and vol_ratio >= 0.80 and 35 <= rsi <= 58:
            score = (65.0 - abs(rsi - 48.0)) + body_ratio
            return 'SELL', score, f"📉 EMA20 Pullback SELL (RSI {rsi:.1f} | Vol {vol_ratio:.1f}x)"
        return 'NONE', 0.0, f"👀 1H Bear — Watching Pullback ~ ${ema20:.4f}"

    return 'NONE', 0.0, "⏳ Waiting Pullback"


# --- الاستراتيجية 4: Micro-Scalp 15m (v2: ترقية من 5m إلى 15m بستوب أوسع متوازن مع العمولة) ---
def evaluate_scalp_signal(df_15m, df_1h, btc_regime):
    if df_15m is None or df_1h is None or len(df_15m) < 40 or len(df_1h) < 55:
        return 'NONE', 0.0, "⏳ Loading 15m Data"

    h1_close = float(df_1h['close'].iloc[-2])
    h1_ema20 = float(df_1h['EMA20'].iloc[-2])
    h1_ema50 = float(df_1h['EMA50'].iloc[-2])
    h1_adx = float(df_1h['ADX'].iloc[-2]) if 'ADX' in df_1h.columns else 20.0

    if h1_adx < 18.0:
        return 'NONE', 0.0, f"😴 Choppy 1H (ADX {h1_adx:.1f} < 18) — Scalp 15m Paused"

    c = float(df_15m['close'].iloc[-2])
    o = float(df_15m['open'].iloc[-2])
    h = float(df_15m['high'].iloc[-2])
    l = float(df_15m['low'].iloc[-2])
    prev_h = float(df_15m['high'].iloc[-3])
    prev_l = float(df_15m['low'].iloc[-3])

    ema21 = float(df_15m['EMA21'].iloc[-2])
    prev_ema21 = float(df_15m['EMA21'].iloc[-3])
    vwap = float(df_15m['VWAP'].iloc[-2])
    rsi7 = float(df_15m['RSI7'].iloc[-2])
    prev_rsi7 = float(df_15m['RSI7'].iloc[-3])
    min_rsi7 = min(rsi7, prev_rsi7)
    max_rsi7 = max(rsi7, prev_rsi7)

    vol = float(df_15m['volume'].iloc[-2])
    vol_avg = float(df_15m['VOL_SMA20'].iloc[-2])
    vol_ratio = (vol / vol_avg) if vol_avg > 0 else 0.0

    candle_range = max(h - l, 1e-9)
    body_ratio = abs(c - o) / candle_range

    if vol_ratio < 0.85:
        return 'NONE', 0.0, f"😴 Low 15m Vol ({vol_ratio:.1f}x < 0.85x)"

    support_zone = max(ema21, vwap) if abs(ema21 - vwap) / max(c, 1e-9) < 0.010 else ema21
    resist_zone = min(ema21, vwap) if abs(ema21 - vwap) / max(c, 1e-9) < 0.010 else ema21

    if h1_close > h1_ema20 and h1_ema20 > h1_ema50:
        if btc_regime == 'BEARISH':
            return 'NONE', 0.0, "🛡️ Scalp 15m LONG Blocked: BTC Bearish"
        touched_sup = (l <= support_zone * 1.0030) or (prev_l <= prev_ema21 * 1.0030)
        true_dip = min_rsi7 <= 46.0
        if touched_sup and c > ema21 and c > o and body_ratio >= 0.30 and true_dip:
            score = (52.0 - min_rsi7) + body_ratio + (vol_ratio * 0.5)
            return 'BUY', score, f"🚀 15m Scalp BUY (RSI7 {min_rsi7:.1f} | Vol {vol_ratio:.1f}x)"
        return 'NONE', 0.0, f"👀 1H Bull — Watching 15m Dip ~ ${support_zone:.4f} (RSI7 {rsi7:.0f})"

    if h1_close < h1_ema20 and h1_ema20 < h1_ema50:
        if btc_regime == 'BULLISH':
            return 'NONE', 0.0, "🛡️ Scalp 15m SHORT Blocked: BTC Bullish"
        touched_res = (h >= resist_zone * 0.9970) or (prev_h >= prev_ema21 * 0.9970)
        true_pop = max_rsi7 >= 54.0
        if touched_res and c < ema21 and c < o and body_ratio >= 0.30 and true_pop:
            score = (max_rsi7 - 48.0) + body_ratio + (vol_ratio * 0.5)
            return 'SELL', score, f"🚀 15m Scalp SELL (RSI7 {max_rsi7:.1f} | Vol {vol_ratio:.1f}x)"
        return 'NONE', 0.0, f"👀 1H Bear — Watching 15m Rally ~ ${resist_zone:.4f} (RSI7 {rsi7:.0f})"

    return 'NONE', 0.0, "⏳ Waiting Aligned 1H Trend"


# --- الاستراتيجية 5: Smart Auto-Regime (منطق التبديل كما هو) ---
def evaluate_smart_regime_signal(df_15m, df_1h, btc_regime):
    if df_15m is None or df_1h is None or len(df_15m) < 40 or len(df_1h) < 55:
        return 'NONE', 0.0, "⏳ Loading Data"

    recent_min_width = float(df_15m['BB_WIDTH'].iloc[-9:-2].min())
    h1_adx = float(df_1h['ADX'].iloc[-2]) if 'ADX' in df_1h.columns else 20.0
    h1_close = float(df_1h['close'].iloc[-2])
    h1_ema20 = float(df_1h['EMA20'].iloc[-2])
    h1_ema50 = float(df_1h['EMA50'].iloc[-2])

    ema_gap = abs(h1_ema20 - h1_ema50) / max(h1_ema50, 1e-9)
    strong_h1_trend = (
        ((h1_close > h1_ema50 * 1.010) and (h1_ema20 > h1_ema50) and (ema_gap > 0.014))
        or ((h1_close < h1_ema50 * 0.990) and (h1_ema20 < h1_ema50) and (ema_gap > 0.014))
    )

    if h1_adx >= 21.0 or strong_h1_trend:
        if recent_min_width <= 0.045:
            sig, score, status = evaluate_breakout_signal(df_15m, df_1h, btc_regime)
            if sig in ['BUY', 'SELL']:
                return sig, score + 0.5, f"[Auto:Breakout | ADX {h1_adx:.0f}] {status}"

        sig, score, status = evaluate_pullback_signal(df_15m, df_1h, btc_regime)
        if sig in ['BUY', 'SELL']:
            return sig, score + 0.3, f"[Auto:Pullback | ADX {h1_adx:.0f}] {status}"

        sess_sig, sess_score, sess_status = evaluate_session_momentum_signal(df_15m, df_1h, btc_regime)
        return sess_sig, sess_score + 0.2, f"[Auto:Session | ADX {h1_adx:.0f}] {sess_status}"

    ext_sig, ext_score, ext_status = evaluate_extreme_reversion_signal(df_15m, df_1h, btc_regime)
    if ext_sig in ['BUY', 'SELL']:
        return ext_sig, ext_score + 0.4, f"[Auto:Extreme | ADX {h1_adx:.0f}] {ext_status}"

    sig, score, status = evaluate_range_signal(df_15m, df_1h, btc_regime)
    return sig, score, f"[Auto:Range | ADX {h1_adx:.0f}] {status}"


# --- الاستراتيجية 6: Supertrend + EMA200 ---
def evaluate_supertrend_signal(df_15m, df_1h, btc_regime):
    if df_15m is None or df_1h is None or len(df_15m) < 205 or len(df_1h) < 55:
        return 'NONE', 0.0, "⏳ Loading 200-Bar Data"

    h1_adx = float(df_1h['ADX'].iloc[-2]) if 'ADX' in df_1h.columns else 20.0
    if h1_adx < 17.0:
        return 'NONE', 0.0, f"😴 Sideways Chop (1H ADX {h1_adx:.1f} < 17) — ST Paused"

    c = float(df_15m['close'].iloc[-2])
    o = float(df_15m['open'].iloc[-2])
    h = float(df_15m['high'].iloc[-2])
    l = float(df_15m['low'].iloc[-2])
    ema200 = float(df_15m['EMA200'].iloc[-2])
    st_now = int(df_15m['ST_DIR'].iloc[-2])
    recent_dirs = df_15m['ST_DIR'].iloc[-5:-2].values
    rsi = float(df_15m['RSI'].iloc[-2])
    vol = float(df_15m['volume'].iloc[-2])
    vol_avg = float(df_15m['VOL_SMA20'].iloc[-2])
    vol_ratio = (vol / vol_avg) if vol_avg > 0 else 1.0
    body_ratio = abs(c - o) / max(h - l, 1e-9)

    if vol_ratio < 0.85 or body_ratio < 0.30:
        return 'NONE', 0.0, f"👀 ST Watching — Weak Flip Momentum (Vol {vol_ratio:.1f}x)"

    if st_now == 1 and (-1 in recent_dirs):
        if c <= ema200:
            return 'NONE', 0.0, f"🛡️ ST Flip Blocked: Below EMA200 (${ema200:.4f})"
        if btc_regime == 'BEARISH':
            return 'NONE', 0.0, "🛡️ ST LONG Blocked: BTC Bearish"
        if c > o and 45 <= rsi <= 75:
            score = vol_ratio + ((c - ema200) / ema200 * 100.0)
            return 'BUY', score, f"🌊 Supertrend BUY (> EMA200 | ADX {h1_adx:.0f})"

    if st_now == -1 and (1 in recent_dirs):
        if c >= ema200:
            return 'NONE', 0.0, f"🛡️ ST Flip Blocked: Above EMA200 (${ema200:.4f})"
        if btc_regime == 'BULLISH':
            return 'NONE', 0.0, "🛡️ ST SHORT Blocked: BTC Bullish"
        if c < o and 25 <= rsi <= 55:
            score = vol_ratio + ((ema200 - c) / ema200 * 100.0)
            return 'SELL', score, f"🌊 Supertrend SELL (< EMA200 | ADX {h1_adx:.0f})"

    trend_lbl = "Bullish 🟢" if st_now == 1 else "Bearish 🔴"
    ema_pos = "> EMA200" if c > ema200 else "< EMA200"
    return 'NONE', 0.0, f"👀 ST {trend_lbl} ({ema_pos}) — Waiting Flip"


# --- الاستراتيجية 7: زخم الجلسات (Session Momentum: EU + US Active Hours) ---
def evaluate_session_momentum_signal(df_15m, df_1h, btc_regime):
    if df_15m is None or df_1h is None or len(df_15m) < 40 or len(df_1h) < 55:
        return 'NONE', 0.0, "⏳ Loading Data"

    utc_hour = now_utc().hour
    if not (7 <= utc_hour <= 20):
        return 'NONE', 0.0, f"🌙 Off-Session ({utc_hour:02d}:00 UTC) — Waiting EU/US Open"

    c = float(df_15m['close'].iloc[-2])
    o = float(df_15m['open'].iloc[-2])
    h = float(df_15m['high'].iloc[-2])
    l = float(df_15m['low'].iloc[-2])
    vol = float(df_15m['volume'].iloc[-2])
    vol_avg = float(df_15m['VOL_SMA20'].iloc[-2])
    vol_ratio = (vol / vol_avg) if vol_avg > 0 else 0.0

    recent_high = float(df_15m['high'].iloc[-10:-2].max())
    recent_low = float(df_15m['low'].iloc[-10:-2].min())

    candle_range = max(h - l, 1e-9)
    body_ratio = abs(c - o) / candle_range

    h1_close = float(df_1h['close'].iloc[-2])
    h1_ema20 = float(df_1h['EMA20'].iloc[-2])
    h1_ema50 = float(df_1h['EMA50'].iloc[-2])

    if vol_ratio < 1.30:
        return 'NONE', 0.0, f"🕒 Active Session — Low Vol ({vol_ratio:.1f}x < 1.30x)"

    if c > recent_high and c > o and body_ratio >= 0.48:
        if not (h1_close > h1_ema20 and h1_close > h1_ema50):
            return 'NONE', 0.0, "🛡️ Session LONG Blocked: Weak 1H"
        if btc_regime == 'BEARISH':
            return 'NONE', 0.0, "🛡️ Session LONG Blocked: BTC Bearish"
        score = vol_ratio + body_ratio
        return 'BUY', score, f"🕒 Session Breakout BUY (Vol {vol_ratio:.1f}x | High Break)"

    if c < recent_low and c < o and body_ratio >= 0.48:
        if not (h1_close < h1_ema20 and h1_close < h1_ema50):
            return 'NONE', 0.0, "🛡️ Session SHORT Blocked: Weak 1H"
        if btc_regime == 'BULLISH':
            return 'NONE', 0.0, "🛡️ Session SHORT Blocked: BTC Bullish"
        score = vol_ratio + body_ratio
        return 'SELL', score, f"🕒 Session Breakout SELL (Vol {vol_ratio:.1f}x | Low Break)"

    return 'NONE', 0.0, f"👀 Session Active — Watching Range (${recent_low:.4f}–${recent_high:.4f})"


# --- الاستراتيجية 8: ارتداد التشبع الحاد (v2: فلتر ADX <= 20.5 + حارس عكس اتجاه 1H EMA السريع والبيتكوين) ---
def evaluate_extreme_reversion_signal(df_15m, df_1h, btc_regime):
    if df_15m is None or df_1h is None or len(df_15m) < 40 or len(df_1h) < 55:
        return 'NONE', 0.0, "⏳ Loading Data"

    h1_adx = float(df_1h['ADX'].iloc[-2]) if 'ADX' in df_1h.columns else 20.0
    if h1_adx > 20.5:
        return 'NONE', 0.0, f"⏸️ Trend Active (1H ADX {h1_adx:.1f} > 20.5) — Extreme Paused"

    h1_close = float(df_1h['close'].iloc[-2])
    h1_ema20 = float(df_1h['EMA20'].iloc[-2])
    h1_ema50 = float(df_1h['EMA50'].iloc[-2])

    coin_h1_bull = (
        (h1_close > h1_ema20 and h1_ema20 > h1_ema50)
        or (h1_close > h1_ema20 * 1.004 and h1_close > h1_ema50 * 1.004)
    )
    coin_h1_bear = (
        (h1_close < h1_ema20 and h1_ema20 < h1_ema50)
        or (h1_close < h1_ema20 * 0.996 and h1_close < h1_ema50 * 0.996)
    )

    c = float(df_15m['close'].iloc[-2])
    o = float(df_15m['open'].iloc[-2])
    h = float(df_15m['high'].iloc[-2])
    l = float(df_15m['low'].iloc[-2])
    prev_h = float(df_15m['high'].iloc[-3])
    prev_l = float(df_15m['low'].iloc[-3])

    bb_up = float(df_15m['BB_UPPER'].iloc[-2])
    bb_low = float(df_15m['BB_LOWER'].iloc[-2])
    prev_bb_up = float(df_15m['BB_UPPER'].iloc[-3])
    prev_bb_low = float(df_15m['BB_LOWER'].iloc[-3])

    rsi = float(df_15m['RSI'].iloc[-2])
    prev_rsi = float(df_15m['RSI'].iloc[-3])
    min_rsi = min(rsi, prev_rsi)
    max_rsi = max(rsi, prev_rsi)

    candle_range = max(h - l, 1e-9)
    body_ratio = abs(c - o) / candle_range

    pierced_low = (l < bb_low) or (prev_l < prev_bb_low)
    if pierced_low and c > bb_low and c > o and body_ratio >= 0.22 and min_rsi <= 30.0:
        if coin_h1_bear:
            return 'NONE', 0.0, "🛡️ Extreme LONG Blocked: 1H Coin Downtrend"
        if btc_regime == 'BEARISH':
            return 'NONE', 0.0, f"🛡️ Extreme LONG Blocked: BTC Bearish (RSI {min_rsi:.1f})"
        score = (35.0 - min_rsi) + body_ratio
        return 'BUY', score, f"🎯 Extreme Oversold BUY (RSI {min_rsi:.1f} | ADX {h1_adx:.0f})"

    pierced_up = (h > bb_up) or (prev_h > prev_bb_up)
    if pierced_up and c < bb_up and c < o and body_ratio >= 0.22 and max_rsi >= 70.0:
        if coin_h1_bull:
            return 'NONE', 0.0, "🛡️ Extreme SHORT Blocked: 1H Coin Uptrend"
        if btc_regime == 'BULLISH':
            return 'NONE', 0.0, f"🛡️ Extreme SHORT Blocked: BTC Bullish (RSI {max_rsi:.1f})"
        score = (max_rsi - 65.0) + body_ratio
        return 'SELL', score, f"🎯 Extreme Overbought SELL (RSI {max_rsi:.1f} | ADX {h1_adx:.0f})"

    return 'NONE', 0.0, f"👀 Waiting Extreme RSI (Current: {rsi:.1f} | ADX {h1_adx:.0f} | Target <=30 or >=70)"


# ==========================================
# 5. دوال الإدارة وحراس المخاطر + تحليلات الأداء والتداخل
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


def _parse_trade_datetime(dt_str):
    if not dt_str or dt_str == "N/A":
        return None
    for fmt in ("%Y-%m-%d %I:%M:%S %p", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(dt_str.strip(), fmt)
        except ValueError:
            continue
    return None


def _parse_trade_date(dt_str):
    dt = _parse_trade_datetime(dt_str)
    return dt.date() if dt is not None else None


def _get_trade_close_utc_date(trade):
    close_ts = trade.get("close_timestamp")
    if close_ts is not None:
        try:
            return datetime.fromtimestamp(float(close_ts), tz=timezone.utc).date()
        except Exception:
            pass
    dt_naive = _parse_trade_datetime(trade.get("close_time"))
    if dt_naive is None:
        return None
    try:
        return dt_naive.replace(tzinfo=CAIRO_TZ).astimezone(timezone.utc).date()
    except Exception:
        return dt_naive.date()


def _get_trade_sort_key(trade, fallback_idx=0):
    close_ts = trade.get("close_timestamp")
    if close_ts is not None:
        try:
            return (float(close_ts), fallback_idx)
        except Exception:
            pass
    dt_naive = _parse_trade_datetime(trade.get("close_time")) or _parse_trade_datetime(trade.get("open_time"))
    if dt_naive is not None:
        try:
            return (dt_naive.replace(tzinfo=CAIRO_TZ).timestamp(), fallback_idx)
        except Exception:
            pass
    return (0.0, fallback_idx)


def get_daily_lock_status(state, start_cap=20.0):
    """قفل الخسارة اليومي (UTC): ستوبين SL متتاليين أو خسارة اليوم >= 2.5% من رصيد بداية اليوم."""
    today_utc = now_utc().date()
    today_trades = []
    for idx, t in enumerate(state.get('closed_trades', [])):
        if _get_trade_close_utc_date(t) == today_utc:
            today_trades.append((idx, t))

    today_trades.sort(key=lambda pair: _get_trade_sort_key(pair[1], pair[0]))

    today_net = 0.0
    consec_sl = 0
    for _, t in today_trades:
        net_v = float(t.get('net_pnl_usd', 0.0) or 0.0)
        mode_s = str(t.get('mode', ''))
        today_net += net_v
        if "Stop Loss Hit" in mode_s and net_v < -0.005:
            consec_sl += 1
        elif net_v > 0.005:
            consec_sl = 0

    raw_realized = state.get('realized_pnl')
    realized = float(start_cap if raw_realized is None else raw_realized)
    day_start_equity = realized - today_net
    if day_start_equity <= 0:
        day_start_equity = float(start_cap)
    loss_limit_usd = day_start_equity * DAILY_MAX_LOSS_PCT

    hit_consec_sl = consec_sl >= DAILY_MAX_CONSEC_SL
    hit_daily_loss = today_net <= -(loss_limit_usd - 1e-6)
    locked = hit_consec_sl or hit_daily_loss

    reasons = []
    if hit_consec_sl:
        reasons.append(f"{consec_sl}/{DAILY_MAX_CONSEC_SL} SL متتالي")
    if hit_daily_loss:
        reasons.append(f"{today_net:+.2f}$ / -{loss_limit_usd:.2f}$ ({DAILY_MAX_LOSS_PCT*100:.1f}%)")

    return {
        'locked': locked,
        'today_net': today_net,
        'consec_sl': consec_sl,
        'loss_limit_usd': loss_limit_usd,
        'day_start_equity': day_start_equity,
        'short_reason': " | ".join(reasons) if reasons else "OK",
        'today_trades_count': len(today_trades),
    }


def has_unprotected_same_side(active_trades, side):
    """يمنع فتح صفقة ثانية في نفس الاتجاه طالما توجد صفقة مفتوحة لم تُؤمّن على التعادل (BE/TP1) بعد."""
    for tr in active_trades.values():
        if tr.get('side', 'BUY') == side:
            if not (tr.get('be_locked', False) or tr.get('tp1_hit', False)):
                return True
    return False


def get_earliest_trade_date(bot_data):
    earliest = None
    for strat_key in ACTIVE_STRATEGIES:
        state = bot_data.get(strat_key, {})
        for t in state.get("closed_trades", []):
            t_date = _parse_trade_date(t.get("close_time")) or _parse_trade_date(t.get("open_time"))
            if t_date is not None and (earliest is None or t_date < earliest):
                earliest = t_date
    return earliest or now_cairo().date()


def filter_closed_trades_by_date(closed_trades, start_date=None):
    if start_date is None:
        return closed_trades
    filtered = []
    for t in closed_trades:
        t_date = _parse_trade_date(t.get("close_time")) or _parse_trade_date(t.get("open_time"))
        if t_date is None or t_date >= start_date:
            filtered.append(t)
    return filtered


def build_overlap_info(bot_data):
    """تنبيه قراءة فقط لتكرار نفس العملة بين الاستراتيجيات (بدون منع أي صفقة)."""
    sym_map = {}
    for k in ACTIVE_STRATEGIES:
        active = bot_data.get(k, {}).get('active_trades', {})
        for sym, tr in active.items():
            side = tr.get('side', 'BUY')
            sym_map.setdefault(sym, []).append((k, side))

    per_strat_notes = {k: [] for k in ACTIVE_STRATEGIES}
    per_trade_shared = {}
    summary_rows = []

    for sym, entries in sorted(sym_map.items()):
        short_sym = sym.split('/')[0]
        if len(entries) < 2:
            continue
        sides = set(s for _, s in entries)

        for k, s in entries:
            same_others = [STRAT_SHORT_LABELS[ok] for ok, os_ in entries if ok != k and os_ == s]
            opp_others = [STRAT_SHORT_LABELS[ok] for ok, os_ in entries if ok != k and os_ != s]
            if same_others:
                per_strat_notes[k].append(f"{short_sym} {s} (×{len(same_others) + 1})")
                per_trade_shared[(k, sym)] = f"⚠️ Shared w/ {', '.join(same_others)}"
            elif opp_others:
                per_strat_notes[k].append(f"{short_sym} ⚡vs {', '.join(opp_others)}")
                per_trade_shared[(k, sym)] = f"🔀 Opposite w/ {', '.join(opp_others)}"

        if len(sides) > 1:
            overlap_type = "🔀 اتجاه متعاكس (Hedge/Conflict)"
        else:
            overlap_type = f"⚠️ نفس الاتجاه ({next(iter(sides))} ×{len(entries)})"

        strats_txt = " | ".join(f"{STRAT_SHORT_LABELS[k]} ({s})" for k, s in entries)
        summary_rows.append({
            "🪙 Symbol": sym,
            "🔢 Count": len(entries),
            "🚦 Type": overlap_type,
            "⚔️ Strategies": strats_txt,
        })

    return per_strat_notes, per_trade_shared, summary_rows


def build_strategy_readiness_df(bot_data, start_date=None, target_sample=25, overlap_notes=None, start_cap=20.0, trade_margin=5.0, daily_locks=None):
    strat_labels = {
        'breakout':   "⚡ 1. Volatility Breakout",
        'pullback':   "📈 2. Trend Pullback",
        'range':      "🔄 3. Range Reversion",
        'scalp':      "🚀 4. Micro-Scalp 15m",
        'smart':      "🧠 5. Smart Auto-Regime",
        'supertrend': "🌊 6. Supertrend + EMA200",
        'session':    "🕒 7. Session Momentum",
        'extreme':    "🎯 8. RSI + BB Extreme",
    }
    rows = []
    min_exp_target = max(0.01, float(trade_margin) * 0.01)  # $0.05 عند هامش $5

    for strat_key in ACTIVE_STRATEGIES:
        state = bot_data.get(strat_key, {})
        raw_closed = state.get('closed_trades', [])
        closed = filter_closed_trades_by_date(raw_closed, start_date)
        total = len(closed)
        ov_txt = ", ".join(overlap_notes.get(strat_key, [])) if overlap_notes else ""
        ov_disp = ov_txt if ov_txt else "—"

        d_lock = (daily_locks or {}).get(strat_key) or get_daily_lock_status(state, start_cap)
        guard_disp = f"🔒 {d_lock['short_reason']}" if d_lock['locked'] else f"✅ Open ({d_lock['today_net']:+.2f}$)"

        if total == 0:
            rows.append({
                "⚔️ Strategy": strat_labels[strat_key],
                "📊 Closed": 0,
                "💵 Net PnL": "$0.00",
                "🎯 Win Rate": "—",
                "⚖️ Profit Factor": "—",
                "📈 Expectancy": "—",
                "📉 Max DD": "—",
                "💎 Return/DD": "—",
                "💰 Avg Win / Loss": "—",
                "🚀 TP2 Hit %": "—",
                "🔢 Max Streak": "—",
                "🔒 Daily Guard": guard_disp,
                "⚠️ Overlap": ov_disp,
                "🚦 Verdict": "⏳ في انتظار صفقات مغلقة",
            })
            continue

        ordered_closed = [t for _, t in sorted(enumerate(closed), key=lambda pair: _get_trade_sort_key(pair[1], pair[0]))]

        wins_pnl = [float(t.get('net_pnl_usd', 0.0) or 0.0) for t in ordered_closed if float(t.get('net_pnl_usd', 0.0) or 0.0) > 0]
        losses_pnl = [float(t.get('net_pnl_usd', 0.0) or 0.0) for t in ordered_closed if float(t.get('net_pnl_usd', 0.0) or 0.0) < 0]

        win_rate = (len(wins_pnl) / total) * 100.0
        gross_profit = sum(wins_pnl)
        gross_loss = abs(sum(losses_pnl))
        net_sum = sum(float(t.get('net_pnl_usd', 0.0) or 0.0) for t in ordered_closed)

        if gross_loss > 0:
            pf_val = gross_profit / gross_loss
            pf_disp = f"{pf_val:.2f}"
        elif gross_profit > 0:
            pf_val = 99.0
            pf_disp = "∞ (No Loss)"
        else:
            pf_val = 0.0
            pf_disp = "0.00"

        expectancy = net_sum / total
        exp_disp = f"{expectancy:+.3f}$"

        cum_pnl = 0.0
        peak_pnl = 0.0
        max_dd = 0.0
        max_streak = 0
        curr_streak = 0
        for t in ordered_closed:
            net_v = float(t.get('net_pnl_usd', 0.0) or 0.0)
            cum_pnl += net_v
            if cum_pnl > peak_pnl:
                peak_pnl = cum_pnl
            dd = peak_pnl - cum_pnl
            if dd > max_dd:
                max_dd = dd

            if net_v < -0.005:
                curr_streak += 1
                if curr_streak > max_streak:
                    max_streak = curr_streak
            else:
                curr_streak = 0

        max_dd_disp = f"-${max_dd:.2f}" if max_dd > 0.0001 else "$0.00"
        if max_dd > 0.0001:
            ret_dd_disp = f"{net_sum / max_dd:.2f}" if net_sum > 0 else "—"
        elif net_sum > 0:
            ret_dd_disp = "∞"
        else:
            ret_dd_disp = "—"

        avg_win = (gross_profit / len(wins_pnl)) if wins_pnl else 0.0
        avg_loss = (gross_loss / len(losses_pnl)) if losses_pnl else 0.0
        avg_wl_disp = f"+${avg_win:.2f} / -${avg_loss:.2f}"

        tp2_hits = sum(
            1 for t in ordered_closed
            if "TP2 Hit" in str(t.get('mode', '')) or "Full Target Hit" in str(t.get('mode', ''))
        )
        tp2_rate = (tp2_hits / total) * 100.0

        if total < target_sample:
            readiness = f"⏳ عينة التقييم ({total}/{target_sample})"
        elif pf_val >= 1.50 and expectancy >= min_exp_target and max_dd <= (start_cap * 0.06) and max_streak <= 3:
            readiness = "🟢 المرشح الأول للتفعيل"
        elif pf_val >= 1.20 and expectancy > 0 and max_dd <= (start_cap * 0.10):
            readiness = "🟡 أداء جيد (تحتاج متابعة)"
        else:
            readiness = "🔴 ضعيفة (تُستبعد)"

        rows.append({
            "⚔️ Strategy": strat_labels[strat_key],
            "📊 Closed": total,
            "💵 Net PnL": f"{net_sum:+.2f}$",
            "🎯 Win Rate": f"{win_rate:.0f}%",
            "⚖️ Profit Factor": pf_disp,
            "📈 Expectancy": exp_disp,
            "📉 Max DD": max_dd_disp,
            "💎 Return/DD": ret_dd_disp,
            "💰 Avg Win / Loss": avg_wl_disp,
            "🚀 TP2 Hit %": f"{tp2_rate:.0f}%",
            "🔢 Max Streak": max_streak,
            "🔒 Daily Guard": guard_disp,
            "⚠️ Overlap": ov_disp,
            "🚦 Verdict": readiness,
        })

    return pd.DataFrame(rows)


def _calc_group_metrics(trades_list):
    total = len(trades_list)
    if total == 0:
        return 0, 0, 0, 0.0, 0.0, "—", 0.0, 0.0, 0.0
    wins_p = [float(t.get('net_pnl_usd', 0.0) or 0.0) for t in trades_list if float(t.get('net_pnl_usd', 0.0) or 0.0) > 0]
    losses_p = [float(t.get('net_pnl_usd', 0.0) or 0.0) for t in trades_list if float(t.get('net_pnl_usd', 0.0) or 0.0) < 0]
    net_sum = sum(float(t.get('net_pnl_usd', 0.0) or 0.0) for t in trades_list)
    gp = sum(wins_p)
    gl = abs(sum(losses_p))
    wr = (len(wins_p) / total) * 100.0
    pf_disp = f"{gp / gl:.2f}" if gl > 0 else ("∞" if gp > 0 else "0.00")
    worst_usd = min((float(t.get('net_pnl_usd', 0.0) or 0.0) for t in trades_list), default=0.0)
    avg_w = (gp / len(wins_p)) if wins_p else 0.0
    avg_l = (gl / len(losses_p)) if losses_p else 0.0
    return total, len(wins_p), len(losses_p), wr, net_sum, pf_disp, worst_usd, avg_w, avg_l


def build_side_breakdown_df(bot_data, start_date=None):
    buckets = {'BUY': [], 'SELL': []}
    for k in ACTIVE_STRATEGIES:
        closed = filter_closed_trades_by_date(bot_data.get(k, {}).get('closed_trades', []), start_date)
        for ct in closed:
            side = ct.get('side', 'BUY')
            buckets.setdefault(side, []).append(ct)

    rows = []
    for side, label in [('BUY', '🟢 LONG (BUY)'), ('SELL', '🔴 SHORT (SELL)')]:
        tot, w, l, wr, net_s, pf_d, worst_u, avg_w, avg_l = _calc_group_metrics(buckets.get(side, []))
        rows.append({
            "↕️ Direction": label,
            "📊 Trades": tot,
            "✅ W / ❌ L": f"{w}W / {l}L",
            "🎯 Win Rate": f"{wr:.1f}%" if tot > 0 else "—",
            "⚖️ PF": pf_d,
            "💰 Avg W/L": f"+${avg_w:.2f} / -${avg_l:.2f}" if tot > 0 else "—",
            "💵 Net PnL": f"{net_s:+.2f}$",
            "🛑 Worst Trade": f"{worst_u:+.2f}$" if tot > 0 else "—",
        })
    return pd.DataFrame(rows)


def build_symbol_breakdown_df(bot_data, start_date=None):
    buckets = {sym: [] for sym in SYMBOLS}
    for k in ACTIVE_STRATEGIES:
        closed = filter_closed_trades_by_date(bot_data.get(k, {}).get('closed_trades', []), start_date)
        for ct in closed:
            sym = ct.get('symbol', 'UNKNOWN')
            buckets.setdefault(sym, []).append(ct)

    raw_rows = []
    for sym, tr_list in buckets.items():
        tot, w, l, wr, net_s, pf_d, worst_u, _, _ = _calc_group_metrics(tr_list)
        if tot == 0:
            rating = "⏳ No Trades"
        elif net_s > 0.25 and wr >= 55:
            rating = "🟢 Strong"
        elif net_s < -0.25 or wr < 40:
            rating = "🔴 Drain"
        else:
            rating = "🟡 Mixed"
        raw_rows.append((net_s, {
            "🪙 Symbol": sym,
            "📊 Trades": tot,
            "✅ W / ❌ L": f"{w}W / {l}L",
            "🎯 Win Rate": f"{wr:.1f}%" if tot > 0 else "—",
            "⚖️ PF": pf_d,
            "💵 Net PnL": f"{net_s:+.2f}$",
            "🛑 Worst Trade": f"{worst_u:+.2f}$" if tot > 0 else "—",
            "📌 Status": rating,
        }))

    raw_rows.sort(key=lambda x: x[0], reverse=True)
    return pd.DataFrame([r for _, r in raw_rows])


def _extract_weekday_from_str(dt_str):
    dt = _parse_trade_datetime(dt_str)
    return dt.strftime("%A") if dt is not None else None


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


def _get_deadline_candle_close(df_watch, deadline_ms, tf_sec):
    """يجلب سعر إغلاق الشمعة التي أغلقت عند لحظة انتهاء المهلة لتجنب تسعير متأخر."""
    if df_watch is None or len(df_watch) == 0:
        return None, None
    ts_vals = pd.to_numeric(df_watch['timestamp'], errors='coerce')
    tf_ms = tf_sec * 1000.0

    closed_at_deadline = df_watch[ts_vals <= (deadline_ms - tf_ms)]
    if len(closed_at_deadline) > 0:
        row = closed_at_deadline.iloc[-1]
        return float(row['close']), float(row['timestamp'])

    opened_before = df_watch[ts_vals <= deadline_ms]
    if len(opened_before) > 0:
        row = opened_before.iloc[-1]
        return float(row['close']), float(row['timestamp'])

    row = df_watch.iloc[0]
    return float(row['close']), float(row['timestamp'])


def evaluate_trade_excursions(trade, df_watch, live_price, max_ts_ms=None, tf_sec=900):
    side = trade.get('side', 'BUY')
    entry = float(trade['entry'])
    tp1 = float(trade.get('tp1', entry * (1.011 if side == 'BUY' else 0.989)))
    tp2 = float(trade.get('tp2', trade.get('tp', entry * (1.022 if side == 'BUY' else 0.978))))
    sl = float(trade['sl'])

    open_ts_ms = float(trade.get('open_timestamp', 0.0) or 0.0) * 1000.0
    sl_upd_ms = float(trade.get('sl_updated_timestamp', open_ts_ms / 1000.0) or 0.0) * 1000.0
    tf_ms = tf_sec * 1000.0

    tp1_reached = False
    tp2_reached = False
    sl_hit = False
    tp1_sl_upd_sec = None

    if df_watch is not None and len(df_watch) > 0 and open_ts_ms > 0:
        for _, row in df_watch.iterrows():
            c_open_ms = float(row['timestamp'])
            if c_open_ms < open_ts_ms:
                continue
            if max_ts_ms is not None and c_open_ms >= max_ts_ms:
                break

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

            # افتراض تحفّظي واقعي: لو لمست نفس الشمعة الستوب والهدف معاً، يُحتسب الستوب أولاً
            if bar_sl:
                sl_hit = True
                break
            if bar_tp1 and not tp1_reached:
                tp1_reached = True
                # تفعيل ستوب التعادل من بداية الشمعة التالية لضرب TP1
                tp1_sl_upd_sec = (c_open_ms + tf_ms) / 1000.0
            if bar_tp2:
                tp2_reached = True
                break

    # لا نختبر السعر اللحظي الحالي إذا كانت الصفقة قد تجاوزت مهلتها القصوى بالفعل قبل هذا الفحص
    if not sl_hit and not tp2_reached and live_price is not None and max_ts_ms is None:
        lp = float(live_price)
        if side == 'BUY':
            if lp <= sl:
                sl_hit = True
            else:
                if lp >= tp1 and not tp1_reached:
                    tp1_reached = True
                    tp1_sl_upd_sec = time.time()
                if lp >= tp2:
                    tp2_reached = True
        else:
            if lp >= sl:
                sl_hit = True
            else:
                if lp <= tp1 and not tp1_reached:
                    tp1_reached = True
                    tp1_sl_upd_sec = time.time()
                if lp <= tp2:
                    tp2_reached = True

    return tp1_reached, tp2_reached, sl_hit, tp1_sl_upd_sec


def evaluate_smart_time_exit(trade, strat_type, live_price, df_watch, elapsed_sec):
    rules = get_trade_time_rule(strat_type, trade)
    tf_sec = rules['tf_sec']
    base_sec = rules['base_candles'] * tf_sec
    hard_max_sec = (rules['base_candles'] + rules['grace_candles']) * tf_sec

    if elapsed_sec < base_sec:
        return False, False, "", None

    base_mins = int(base_sec // 60)
    hard_mins = int(hard_max_sec // 60)
    elapsed_mins = int(elapsed_sec // 60)

    if elapsed_sec >= hard_max_sec:
        return True, False, f"{hard_mins}m Hard Max", hard_max_sec

    if live_price is None:
        return False, False, "", None

    if trade.get('tp1_hit', False):
        return False, True, f"TP1 Secured (+{hard_mins - elapsed_mins}m left)", None

    side = trade.get('side', 'BUY')
    entry = float(trade['entry'])
    lp = float(live_price)

    raw_move_pct = ((lp - entry) / entry) if side == 'BUY' else ((entry - lp) / entry)
    net_move_pct = raw_move_pct - OKX_ROUND_TRIP_FEE

    if net_move_pct > 0:
        return False, True, f"In Profit ({net_move_pct*100:+.2f}%)", None

    is_rebounding = False
    if df_watch is not None and len(df_watch) >= 4:
        c_prev = df_watch.iloc[-3]
        c_last = df_watch.iloc[-2]
        if side == 'BUY':
            is_rebounding = (float(c_last['close']) > float(c_last['open'])) and (float(c_last['close']) > float(c_prev['close']))
        else:
            is_rebounding = (float(c_last['close']) < float(c_last['open'])) and (float(c_last['close']) < float(c_prev['close']))

    if abs(raw_move_pct) <= 0.0012 and is_rebounding:
        return False, True, f"Rebounding ({elapsed_mins}m/{hard_mins}m)", None

    return True, False, f"{base_mins}m Base Max", base_sec


def update_strategy_trades(state, strat_type, live_prices, dfs_cache, default_margin, default_lev):
    changed = False

    for sym, trade in list(state['active_trades'].items()):
        legacy_5m = is_legacy_5m_trade(strat_type, trade)
        watch_tf = '5m' if legacy_5m else '15m'
        rules = get_trade_time_rule(strat_type, trade)
        tf_sec = rules['tf_sec']
        hard_max_sec = (rules['base_candles'] + rules['grace_candles']) * tf_sec

        side = trade.get('side', 'BUY')
        margin = float(trade.get('margin', default_margin))
        lev = float(trade.get('leverage', default_lev))
        pos_size = margin * lev
        entry = float(trade['entry'])
        tp1_split = float(trade.get('tp1_split', 0.70 if strat_type == 'range' else 0.50))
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
                'close_timestamp': time.time(),
                'duration': duration_str
            })
            state['active_trades'].pop(sym, None)
            changed = True
            continue

        live_price = live_prices.get(sym)
        df_watch = dfs_cache.get((sym, watch_tf))
        if live_price is None and df_watch is None:
            continue

        open_ts = float(trade.get('open_timestamp', time.time()))
        elapsed_sec = time.time() - open_ts
        is_delayed_hard_max = elapsed_sec > (hard_max_sec + tf_sec)
        max_check_ts_ms = (open_ts + hard_max_sec) * 1000.0 if is_delayed_hard_max else None

        tp1 = float(trade.get('tp1', entry * (1.011 if side == 'BUY' else 0.989)))
        tp2 = float(trade.get('tp2', trade.get('tp', entry * (1.022 if side == 'BUY' else 0.978))))

        tp1_reached, tp2_reached, sl_hit, tp1_sl_upd_sec = evaluate_trade_excursions(
            trade, df_watch, live_price, max_ts_ms=max_check_ts_ms, tf_sec=tf_sec
        )

        if tp1_reached and not trade.get('tp1_hit', False) and not tp2_reached and not sl_hit:
            part_pos = pos_size * tp1_split
            tp1_move_pct = abs(tp1 - entry) / entry
            tp1_net = (part_pos * tp1_move_pct) - (part_pos * OKX_ROUND_TRIP_FEE)
            trade['tp1_hit'] = True
            trade['tp1_pnl_usd'] = tp1_net
            trade['tp1_pct'] = tp1_move_pct * 100.0
            trade['be_locked'] = True
            trade['sl'] = entry * 1.0020 if side == 'BUY' else entry * 0.9980
            trade['sl_updated_timestamp'] = tp1_sl_upd_sec if tp1_sl_upd_sec is not None else time.time()

            _, _, sl_after_tp1, _ = evaluate_trade_excursions(
                trade,
                df_watch,
                None if is_delayed_hard_max else live_price,
                max_ts_ms=max_check_ts_ms,
                tf_sec=tf_sec
            )
            if sl_after_tp1:
                sl_hit = True

            logger.info(f"TP1 HIT ({strat_type}) | {sym} | {side} | Secured=${tp1_net:+.2f} | New BE SL=${trade['sl']:.4f}")
            changed = True

        # تأمين الصفقة على نقطة الدخول (Breakeven) بعد 120 دقيقة إذا حققت ربحاً مريحاً (+0.55%)
        if (
            strat_type in ('pullback', 'smart')
            and not trade.get('tp1_hit', False)
            and not trade.get('be_locked', False)
            and not is_delayed_hard_max
            and elapsed_sec >= (120 * 60)
            and live_price is not None
        ):
            lp = float(live_price)
            raw_gain = ((lp - entry) / entry) if side == 'BUY' else ((entry - lp) / entry)
            if raw_gain >= 0.0055:
                trade['be_locked'] = True
                trade['sl'] = entry * 1.0020 if side == 'BUY' else entry * 0.9980
                trade['sl_updated_timestamp'] = time.time()
                logger.info(f"TIME BE LOCKED ({strat_type}) | {sym} | {side} | New BE SL=${trade['sl']:.4f}")
                changed = True

        time_expired, _, time_exit_label, deadline_limit_sec = evaluate_smart_time_exit(
            trade, strat_type, live_price, df_watch, elapsed_sec
        )

        if tp2_reached or sl_hit or time_expired:
            close_ts_now = time.time()
            close_time_str = now_cairo().strftime('%Y-%m-%d %I:%M:%S %p')
            duration_str = format_duration(elapsed_sec)
            tp1_done = trade.get('tp1_hit', False)
            tp1_usd = float(trade.get('tp1_pnl_usd', 0.0))
            tp1_pct = float(trade.get('tp1_pct', 0.75 if legacy_5m else 1.05))
            is_fast_cd = legacy_5m

            if tp2_reached and not sl_hit:
                close_p = tp2
                move_pct = abs(close_p - entry) / entry
                if not tp1_done:
                    # محاكاة مطابقة لأوامر TP1/TP2 على OKX حتى لو قفز السعر فوق الهدفين معاً
                    part_pos = pos_size * tp1_split
                    tp1_move_pct = min(abs(tp1 - entry) / entry, move_pct)
                    tp1_usd = (part_pos * tp1_move_pct) - (part_pos * OKX_ROUND_TRIP_FEE)
                    tp1_pct = tp1_move_pct * 100.0
                    split_tag = " [Gap Split]"
                else:
                    split_tag = ""

                rem_pos = pos_size * rem_split
                rem_net = (rem_pos * move_pct) - (rem_pos * OKX_ROUND_TRIP_FEE)
                total_net = tp1_usd + rem_net
                close_reason = f"🎯 TP1 (+{tp1_pct:.2f}%) + 🚀 TP2 Hit (+{move_pct*100:.2f}%){split_tag}"
                cooldown_mins = 15 if is_fast_cd else (30 if strat_type == 'scalp' else 45)
            elif sl_hit:
                close_p = float(trade['sl'])
                signed_move = ((close_p - entry) / entry) if side == 'BUY' else ((entry - close_p) / entry)
                if tp1_done:
                    rem_pos = pos_size * rem_split
                    rem_net = (rem_pos * signed_move) - (rem_pos * OKX_ROUND_TRIP_FEE)
                    total_net = tp1_usd + rem_net
                    close_reason = f"🎯 TP1 Secured (+{tp1_pct:.2f}%) + 🛡️ TP2 Breakeven Exit"
                    cooldown_mins = 15 if is_fast_cd else (30 if strat_type == 'scalp' else 45)
                else:
                    total_net = (pos_size * signed_move) - (pos_size * OKX_ROUND_TRIP_FEE)
                    if trade.get('be_locked', False):
                        close_reason = "🛡️ Breakeven Exit (Risk-Free)"
                        cooldown_mins = 15 if is_fast_cd else (30 if strat_type == 'scalp' else 45)
                    else:
                        close_reason = f"🛑 Stop Loss Hit ({signed_move*100:.2f}%)"
                        cooldown_mins = 30 if is_fast_cd else (60 if strat_type == 'scalp' else 90)
            else:
                # لو تأخر الفحص بأكثر من شمعة واحدة عن المهلة، نغلق على سعر شمعة انتهاء المهلة
                deadline_tag = ""
                close_p = None
                if deadline_limit_sec is not None and elapsed_sec > (deadline_limit_sec + tf_sec):
                    deadline_ms = (open_ts + deadline_limit_sec) * 1000.0
                    dl_close, _ = _get_deadline_candle_close(df_watch, deadline_ms, tf_sec)
                    if dl_close is not None:
                        close_p = dl_close
                        deadline_tag = " [Deadline Candle]"
                        duration_str = f"{format_duration(deadline_limit_sec)} (poll {format_duration(elapsed_sec)})"
                if close_p is None:
                    if live_price is not None:
                        close_p = float(live_price)
                    elif df_watch is not None and len(df_watch) >= 2:
                        close_p = float(df_watch['close'].iloc[-2])
                    else:
                        close_p = entry

                signed_move = ((close_p - entry) / entry) if side == 'BUY' else ((entry - close_p) / entry)
                if tp1_done:
                    rem_pos = pos_size * rem_split
                    rem_net = (rem_pos * signed_move) - (rem_pos * OKX_ROUND_TRIP_FEE)
                    total_net = tp1_usd + rem_net
                    close_reason = f"🎯 TP1 Secured + ⏰ Time Exit ({time_exit_label}){deadline_tag}"
                else:
                    total_net = (pos_size * signed_move) - (pos_size * OKX_ROUND_TRIP_FEE)
                    close_reason = f"⏰ Time Exit ({time_exit_label} | {signed_move*100:+.2f}%){deadline_tag}"
                cooldown_mins = 15 if is_fast_cd else (30 if strat_type == 'scalp' else 45)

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
                'close_timestamp': close_ts_now,
                'duration': duration_str
            })
            state['active_trades'].pop(sym, None)
            state['cooldowns'][sym] = close_ts_now + (cooldown_mins * 60)
            logger.info(f"CLOSED ({strat_type}) | {sym} | {side} | Net=${total_net:+.2f} ({roi_pct:+.1f}%) | {close_reason}")
            changed = True

    return changed


def calc_atr_levels(entry_price, atr_val, side, strat_type='pullback'):
    if strat_type == 'scalp':
        # v2 (15m): SL -0.75%..1.10% | TP1 +1.05%..1.50% | TP2 +1.70%..2.60%
        sl_dist = min(max(atr_val * 1.3, entry_price * 0.0075), entry_price * 0.0110)
        tp1_dist = min(max(atr_val * 1.8, entry_price * 0.0105), entry_price * 0.0150)
        tp2_dist = min(max(atr_val * 3.0, entry_price * 0.0170), entry_price * 0.0260)
    elif strat_type == 'breakout':
        sl_dist = min(max(atr_val * 1.8, entry_price * 0.0115), entry_price * 0.020)
        tp1_dist = min(max(atr_val * 1.8, entry_price * 0.0135), entry_price * 0.022)
        tp2_dist = min(max(atr_val * 3.2, entry_price * 0.0250), entry_price * 0.042)
    elif strat_type == 'supertrend':
        # رفع سقف الستوب إلى 1.80% ليناسب استراتيجية موجة (8h+2h) بدل ضربه بالذيول
        sl_dist = min(max(atr_val * 1.8, entry_price * 0.0110), entry_price * 0.0180)
        tp1_dist = min(max(atr_val * 1.8, entry_price * 0.0130), entry_price * 0.024)
        tp2_dist = min(max(atr_val * 3.5, entry_price * 0.0250), entry_price * 0.048)
    elif strat_type == 'extreme':
        sl_dist = min(max(atr_val * 1.4, entry_price * 0.0075), entry_price * 0.015)
        tp1_dist = min(max(atr_val * 1.3, entry_price * 0.0100), entry_price * 0.016)
        tp2_dist = min(max(atr_val * 2.4, entry_price * 0.0180), entry_price * 0.030)
    elif strat_type in ('pullback', 'smart'):
        sl_dist = min(max(atr_val * 1.60, entry_price * 0.0090), entry_price * 0.018)
        tp1_dist = min(max(atr_val * 1.60, entry_price * 0.0095), entry_price * 0.018)
        tp2_dist = min(max(atr_val * 2.80, entry_price * 0.0180), entry_price * 0.034)
    else:
        sl_dist = min(max(atr_val * 1.5, entry_price * 0.0085), entry_price * 0.018)
        tp1_dist = min(max(atr_val * 1.4, entry_price * 0.0110), entry_price * 0.018)
        tp2_dist = min(max(atr_val * 2.8, entry_price * 0.0200), entry_price * 0.035)

    if side == 'BUY':
        return entry_price + tp1_dist, entry_price + tp2_dist, entry_price - sl_dist
    return entry_price - tp1_dist, entry_price - tp2_dist, entry_price + sl_dist


def scan_strategy(state, strat_type, dfs_cache, live_prices, btc_regime, margin, leverage, start_cap=20.0):
    radar_rows = []
    candidates = []
    now_epoch = time.time()
    changed = False
    active_open = len(state['active_trades'])
    daily_lock = get_daily_lock_status(state, start_cap)

    for sym in SYMBOLS:
        df_15m = dfs_cache.get((sym, '15m'))
        df_1h = dfs_cache.get((sym, '1h'))

        if df_15m is None or df_1h is None:
            continue

        curr_price = float(live_prices.get(sym) or df_15m['close'].iloc[-1])
        atr_val = float(df_15m['ATR'].iloc[-2])

        if strat_type == 'scalp':
            rsi_disp = f"{float(df_15m['RSI7'].iloc[-2]):.1f} (7)"
            sig, score, raw_status = evaluate_scalp_signal(df_15m, df_1h, btc_regime)
            mode_label = "🚀 Micro-Scalp 15m"
        elif strat_type == 'breakout':
            rsi_disp = f"{float(df_15m['RSI'].iloc[-2]):.1f}"
            sig, score, raw_status = evaluate_breakout_signal(df_15m, df_1h, btc_regime)
            mode_label = "⚡ Volatility Breakout"
        elif strat_type == 'range':
            rsi_disp = f"{float(df_15m['RSI'].iloc[-2]):.1f}"
            sig, score, raw_status = evaluate_range_signal(df_15m, df_1h, btc_regime)
            mode_label = "🔄 Range Reversion"
        elif strat_type == 'smart':
            rsi_disp = f"{float(df_15m['RSI'].iloc[-2]):.1f}"
            sig, score, raw_status = evaluate_smart_regime_signal(df_15m, df_1h, btc_regime)
            mode_label = "🧠 Smart Auto-Regime"
        elif strat_type == 'supertrend':
            rsi_disp = f"{float(df_15m['RSI'].iloc[-2]):.1f}"
            sig, score, raw_status = evaluate_supertrend_signal(df_15m, df_1h, btc_regime)
            mode_label = "🌊 Supertrend + EMA200"
        elif strat_type == 'session':
            rsi_disp = f"{float(df_15m['RSI'].iloc[-2]):.1f}"
            sig, score, raw_status = evaluate_session_momentum_signal(df_15m, df_1h, btc_regime)
            mode_label = "🕒 Session Momentum"
        elif strat_type == 'extreme':
            rsi_disp = f"{float(df_15m['RSI'].iloc[-2]):.1f}"
            sig, score, raw_status = evaluate_extreme_reversion_signal(df_15m, df_1h, btc_regime)
            mode_label = "🎯 RSI + BB Extreme"
        else:
            rsi_disp = f"{float(df_15m['RSI'].iloc[-2]):.1f}"
            sig, score, raw_status = evaluate_pullback_signal(df_15m, df_1h, btc_regime)
            mode_label = "📈 Trend Pullback"

        if sym in state['active_trades']:
            status = "🟢 Active Trade"
        elif sym in state['cooldowns'] and now_epoch < state['cooldowns'][sym]:
            rem = int((state['cooldowns'][sym] - now_epoch) // 60)
            status = f"🛌 Resting ({rem}m left)"
        elif daily_lock['locked']:
            status = f"🔒 Daily Lock ({daily_lock['short_reason']})"
        elif active_open >= MAX_CONCURRENT_TRADES and sig in ['BUY', 'SELL']:
            status = f"⏸️ Max {MAX_CONCURRENT_TRADES} Trades Active ({raw_status})"
        elif sig in ['BUY', 'SELL'] and has_unprotected_same_side(state['active_trades'], sig):
            status = f"🛡️ Same-Side Guard: Active {sig} not BE-locked ({raw_status})"
        else:
            status = raw_status

        radar_rows.append({
            "🪙 Symbol": sym,
            "💵 Price": f"${curr_price:.4f}",
            "📈 RSI": rsi_disp,
            "📏 ATR%": f"{(atr_val/curr_price)*100:.2f}%",
            "Status": status
        })

        if daily_lock['locked']:
            continue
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
    if not daily_lock['locked'] and candidates and slots_left > 0:
        candidates.sort(key=lambda x: x['rank'], reverse=True)
        opened_now = 0
        for best in candidates:
            if opened_now >= slots_left:
                break

            # منع فتح صفقة ثانية في نفس الاتجاه قبل تأمين الأولى على التعادل (BE/TP1)
            if has_unprotected_same_side(state['active_trades'], best['side']):
                logger.info(
                    f"SKIPPED SAME-SIDE ({strat_type}) | {best['sym']} | {best['side']} | "
                    f"Active same-direction trade not BE-locked yet"
                )
                continue

            exact_entry = fetch_exact_entry_price(best['sym'], best['fallback_price'])
            df_15m_sym = dfs_cache.get((best['sym'], '15m'))

            # منع الدخول المتأخر لو السعر ابتعد كثيراً عن إغلاق شمعة الإشارة (Chase Guard)
            if df_15m_sym is not None and len(df_15m_sym) >= 2:
                sig_close = float(df_15m_sym['close'].iloc[-2])
                max_drift = max(sig_close * 0.0035, best['atr'] * 0.50)
                if abs(exact_entry - sig_close) > max_drift:
                    logger.info(
                        f"SKIPPED CHASE ({strat_type}) | {best['sym']} | {best['side']} | "
                        f"Sig=${sig_close:.4f} Live=${exact_entry:.4f}"
                    )
                    continue

            tp1, tp2, sl = calc_atr_levels(exact_entry, best['atr'], best['side'], strat_type=strat_type)

            if strat_type == 'range':
                if df_15m_sym is not None and len(df_15m_sym) >= 25:
                    bb_up = float(df_15m_sym['BB_UPPER'].iloc[-2])
                    bb_low = float(df_15m_sym['BB_LOWER'].iloc[-2])
                    sl_dist_r = abs(exact_entry - sl)
                    if best['side'] == 'BUY':
                        target_ceil = bb_up * 0.9975
                        if (target_ceil - exact_entry) < max(sl_dist_r * 1.15, exact_entry * 0.015):
                            logger.info(f"SKIPPED LOW R:R (range) | {best['sym']} | BUY")
                            continue
                        tp1 = exact_entry + (target_ceil - exact_entry) * 0.55
                        tp2 = min(target_ceil, exact_entry * 1.028)
                    else:
                        target_floor = bb_low * 1.0025
                        if (exact_entry - target_floor) < max(sl_dist_r * 1.15, exact_entry * 0.015):
                            logger.info(f"SKIPPED LOW R:R (range) | {best['sym']} | SELL")
                            continue
                        tp1 = exact_entry - (exact_entry - target_floor) * 0.55
                        tp2 = max(target_floor, exact_entry * 0.972)

            now_str = now_cairo().strftime('%Y-%m-%d %I:%M:%S %p')
            tp1_split = 0.70 if strat_type == 'range' else 0.50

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
            opened_now += 1
            changed = True

    return radar_rows, changed


def render_arena_tab(state, strat_key, live_prices, radar_rows, default_margin, default_lev, per_trade_shared, daily_lock):
    if daily_lock['locked']:
        st.warning(
            f"🔒 **قفل الخسارة اليومي مفعّل لهذا اليوم (UTC):** {daily_lock['short_reason']} "
            f"— لن تُفتح صفقات جديدة حتى بداية يوم UTC الجديد (`02:00 AM` القاهرة). "
            f"الصفقات المفتوحة حالياً مستمرة في المراقبة والإدارة."
        )
    else:
        st.caption(
            f"🛡️ Daily Guard (UTC): PnL Today **{daily_lock['today_net']:+.2f}$** / Limit **-${daily_lock['loss_limit_usd']:.2f}** "
            f"| Consec SL: **{daily_lock['consec_sl']}/{DAILY_MAX_CONSEC_SL}** | "
            f"Same-Side Entry: requires active same-direction trade to hit TP1/BE first"
        )

    st.markdown(f"### 🟢 Active Trades (Max {MAX_CONCURRENT_TRADES} Concurrent — Auto-Archives on Close)")
    if not state['active_trades']:
        st.info("No active trades right now. Waiting for high-probability setup...")

    fee_pct_disp = f"{OKX_ROUND_TRIP_FEE * 100:.2f}%"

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
        tp1_split = float(trade.get('tp1_split', 0.70 if strat_key == 'range' else 0.50))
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
        tp1_badge = " | 🎯 TP1 Secured + 🛡️ BE" if tp1_done else (" | 🛡️ Time BE Locked" if trade.get('be_locked', False) else "")
        shared_txt = per_trade_shared.get((strat_key, sym), "")
        shared_badge = f" | {shared_txt}" if shared_txt else ""
        legacy_badge = " | [Legacy 5m]" if is_legacy_5m_trade(strat_key, trade) else ""

        elapsed_sec = time.time() - trade.get('open_timestamp', time.time())
        duration_str = format_duration(elapsed_sec)
        rules = get_trade_time_rule(strat_key, trade)
        base_sec = rules['base_candles'] * rules['tf_sec']
        hard_sec = (rules['base_candles'] + rules['grace_candles']) * rules['tf_sec']

        if elapsed_sec >= base_sec:
            time_limit_txt = f" / {format_duration(hard_sec)} Hard Max (✨ Grace Extended)"
        else:
            time_limit_txt = f" / {format_duration(base_sec)} Base (+{format_duration(rules['grace_candles'] * rules['tf_sec'])} Grace)"

        tp1_pct_disp = abs(tp1 - entry) / entry * 100.0
        tp2_pct_disp = abs(tp2 - entry) / entry * 100.0

        header = f"{sym} | {side_badge} ({lev}x){legacy_badge}{tp1_badge}{shared_badge} | Net: ${est_net_usd:+.2f} ({est_roi_pct:+.1f}%)"

        with st.expander(header, expanded=True):
            st.markdown(f"""
            - **Side:** {side_badge} | **Margin:** ${margin:.2f} × **{lev}x** = **${pos_size:.2f}**
            - **Entry:** ${entry:.4f} | **Live:** ${live_price:.4f}
            - **Net PnL (After {fee_pct_disp} Fee):** <span style='color:{pnl_color}'><b>${est_net_usd:+.2f} ({est_roi_pct:+.1f}% ROI)</b></span>
            - **🕒 Opened (Cairo):** {trade.get('open_time', 'N/A')} | **⏳ Duration:** {duration_str}{time_limit_txt}
            - **🎯 TP1 ({split_pct_label}% + BE | +{tp1_pct_disp:.2f}%):** ${tp1:.4f} {'✅ Hit' if tp1_done else ''}
            - **🚀 TP2 (Full Target | +{tp2_pct_disp:.2f}%):** ${tp2:.4f}
            - <span style='color:#ff4b4b'>**🛑 Stop Loss:** ${sl:.4f}</span>
            """, unsafe_allow_html=True)

            if st.button(f"Close {sym} Manually", key=f"arch_{strat_key}_{sym}"):
                close_ts_now = time.time()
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
                    'close_timestamp': close_ts_now,
                    'duration': duration_str
                })
                cd_mins = 15 if is_legacy_5m_trade(strat_key, trade) else (30 if strat_key == 'scalp' else 45)
                state['cooldowns'][sym] = close_ts_now + (cd_mins * 60)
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
                    removed = state['closed_trades'].pop(orig_idx)
                    state['realized_pnl'] -= float(removed.get('net_pnl_usd', 0.0) or 0.0)
                    save_data()
                    st.rerun()

    st.markdown("---")
    st.markdown("### 📡 Strategy Radar")
    st.dataframe(radar_rows, use_container_width=True, hide_index=True)


# ==========================================
# 6. الشريط الجانبي (Sidebar)
# ==========================================
st.sidebar.markdown("### 🧪 Paper Trading Mode (v2)")
st.sidebar.info("🔒 وضع تجريبي آمن: يسحب أسعار OKX الحية للمحاكاة فقط دون أي اتصال بحسابك الحقيقي.")

if is_cloud_configured():
    if st.session_state.get('cloud_sync_error'):
        st.sidebar.warning(f"⚠️ Cloud Sync Issue: {st.session_state['cloud_sync_error']}")
    else:
        sync_t = st.session_state.get('last_cloud_sync') or "Ready"
        st.sidebar.success(f"☁️ Cloud Memory: Synced ({sync_t})")
else:
    st.sidebar.warning("⚠️ JSONBin غير مفعّل — أضف `JSONBIN_BIN_ID` و`JSONBIN_API_KEY` في Secrets أو متغيرات البيئة.")

if st.sidebar.button("☁️ Force Cloud Sync Now"):
    save_data()
    st.rerun()

st.sidebar.caption(f"📏 Fee: {OKX_ROUND_TRIP_FEE * 100:.2f}% Round-Trip | TP1 + BE (+0.20%) + TP2")
st.sidebar.caption(f"🔒 Daily Guard (UTC): {DAILY_MAX_CONSEC_SL} Consec SL or -{DAILY_MAX_LOSS_PCT*100:.1f}%/day")
st.sidebar.caption("🛡️ Same-Side Guard: 2nd trade requires 1st at BE/TP1")
st.sidebar.caption("🚀 Scalp v2: 15m (SL -0.75% | TP1 +1.05% | TP2 +1.70%)")
st.sidebar.caption("🛡️ Range/Extreme: ADX <= 20.5 + 1H EMA Guard | ST SL Cap: 1.80%")
st.sidebar.caption("🕒 Session Momentum: 09:00 AM – 10:00 PM Cairo (07–20 UTC)")

trade_margin = st.sidebar.number_input("Margin / Trade ($):", min_value=1.0, value=5.0, step=0.5)
trade_leverage = st.sidebar.slider("Leverage (x):", min_value=1, max_value=20, value=5)

st.sidebar.markdown("---")
start_cap = st.sidebar.number_input("Starting Capital per Strategy ($):", min_value=5.0, value=20.0, step=1.0)

st.sidebar.markdown("---")
st.sidebar.markdown("### 📅 فلتر تقييم المقارنة")
default_eval_start = get_earliest_trade_date(st.session_state.bot_data)
use_date_filter = st.sidebar.checkbox("تفعيل فلتر تاريخ البداية (فصل القديم)", value=False)
eval_start_date = st.sidebar.date_input(
    "تاريخ بداية التقييم:",
    value=default_eval_start,
    disabled=not use_date_filter
)
target_sample_size = st.sidebar.number_input("عدد الصفقات المطلوب للحكم:", min_value=5, max_value=100, value=25, step=5)
active_filter_date = eval_start_date if use_date_filter else None

st.sidebar.markdown("---")
if st.sidebar.button(f"🔄 Reset All 8 Strategies (${start_cap:.0f} Each + Archive v1)"):
    archived_json = archive_data_snapshot(st.session_state.bot_data)
    archived_file = archive_and_reset_log()
    st.session_state.bot_data = get_default_data(start_cap)
    save_data()
    if archived_json or archived_file:
        st.sidebar.success(f"Reset complete! Archived: `{archived_json or archived_file}`")
    else:
        st.sidebar.success("All 8 strategies reset to equal starting capital!")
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

    states = {k: st.session_state.bot_data[k] for k in ACTIVE_STRATEGIES}

    df_btc_1h = fetch_ohlcv_df('BTC/USDT:USDT', '1h', limit=100)
    btc_regime, btc_price = get_btc_regime(df_btc_1h)
    btc_badge = "🟢 BULLISH" if btc_regime == 'BULLISH' else ("🔴 BEARISH" if btc_regime == 'BEARISH' else "🟡 NEUTRAL")

    needed_syms = set(SYMBOLS)
    for k in ACTIVE_STRATEGIES:
        needed_syms |= set(states[k]['active_trades'].keys())
    live_prices = fetch_live_prices_map(list(needed_syms))

    if live_prices:
        st.session_state['last_successful_scan'] = now_cairo().strftime('%I:%M:%S %p')
        st.session_state['last_successful_scan_ts'] = time.time()

    with col_time:
        last_scan_lbl = st.session_state.get('last_successful_scan') or "Never"
        st.caption(
            f"🕒 Cairo: {now_cairo().strftime('%I:%M:%S %p')} | UTC: {now_utc().strftime('%H:%M')} "
            f"| ✅ Last OKX Scan: {last_scan_lbl} (Auto 15s)"
        )

    last_scan_ts = float(st.session_state.get('last_successful_scan_ts') or 0.0)
    if last_scan_ts > 0 and (time.time() - last_scan_ts) > 120:
        st.warning(f"⚠️ آخر سحب ناجح للأسعار من OKX كان منذ {format_duration(time.time() - last_scan_ts)} — تحقّق من الاتصال أو استقرار الاستضافة.")

    st.info(
        f"🛡️ **BTC Futures Guard (1H):** BTC is **{btc_badge}** (${btc_price:,.1f}) "
        f"— 8 Paper Strategies v2 | Fee: **{OKX_ROUND_TRIP_FEE * 100:.2f}%** "
        f"| Daily Lock: **{DAILY_MAX_CONSEC_SL} SL / -{DAILY_MAX_LOSS_PCT*100:.1f}%**."
    )

    # سحب شموع 5m فقط في حال وجود صفقة Micro-Scalp 5m قديمة لم تُغلق بعد
    has_legacy_5m = any(
        is_legacy_5m_trade('scalp', tr)
        for tr in states['scalp']['active_trades'].values()
    )
    dfs_cache = {}
    for sym in SYMBOLS:
        if has_legacy_5m:
            dfs_cache[(sym, '5m')] = fetch_ohlcv_5m_df(sym, limit=120)
        dfs_cache[(sym, '15m')] = fetch_ohlcv_df(sym, '15m', limit=220)
        dfs_cache[(sym, '1h')] = fetch_ohlcv_df(sym, '1h', limit=100)

    any_changed = False
    radars = {}
    for k in ACTIVE_STRATEGIES:
        c_upd = update_strategy_trades(states[k], k, live_prices, dfs_cache, trade_margin, trade_leverage)
        rad_rows, c_scn = scan_strategy(
            states[k], k, dfs_cache, live_prices, btc_regime, trade_margin, trade_leverage, start_cap=start_cap
        )
        radars[k] = rad_rows
        if c_upd or c_scn:
            any_changed = True

    if any_changed:
        save_data()

    daily_locks = {k: get_daily_lock_status(states[k], start_cap) for k in ACTIVE_STRATEGIES}
    overlap_notes, per_trade_shared, overlap_rows = build_overlap_info(st.session_state.bot_data)

    bals = {k: states[k]['realized_pnl'] for k in ACTIVE_STRATEGIES}
    max_bal = max(bals.values())

    card_meta = [
        ('breakout',   "⚡ 1. Breakout",       "#f39c12"),
        ('pullback',   "📈 2. Pullback",       "#2ecc71"),
        ('range',      "🔄 3. Range",          "#9b59b6"),
        ('scalp',      "🚀 4. Scalp 15m",      "#00d2ff"),
        ('smart',      "🧠 5. Smart Auto",     "#ff6b81"),
        ('supertrend', "🌊 6. Supertrend",     "#1abc9c"),
        ('session',    "🕒 7. Session Mom.",   "#e67e22"),
        ('extreme',    "🎯 8. RSI Extreme",    "#e84393"),
    ]

    st.markdown("### 📊 Live Paper Scoreboard (8 Strategies Comparison — v2)")
    for row_items in (card_meta[:4], card_meta[4:]):
        cols = st.columns(4)
        for col_obj, (k, title_base, border_c) in zip(cols, row_items):
            tot_v, win_v, loss_v, wr_v, act_v = calc_stats(states[k])
            bal_v = bals[k]
            net_v = bal_v - start_cap
            d_lock = daily_locks[k]
            crown = " 🏆" if (bal_v == max_bal and bal_v > start_cap) else ""
            lock_badge = " 🔒" if d_lock['locked'] else ""
            v_col = "#00ff00" if net_v >= 0 else "#ff4b4b"
            day_col = "#00ff00" if d_lock['today_net'] >= 0 else "#ff9f43"
            with col_obj:
                st.markdown(
                    f"<div style='padding:12px; border-radius:10px; background-color:#1e2129; color:#ffffff; border-left: 5px solid {border_c}; margin-bottom:8px;'>"
                    f"<b style='font-size:13px;'>{title_base}{crown}{lock_badge}</b><br>"
                    f"<span style='font-size:22px; color:{v_col}; font-weight:bold;'>${bal_v:.2f}</span> "
                    f"<span style='color:{v_col}; font-size:12px;'>({net_v:+.2f}$)</span><br>"
                    f"<span style='color:#e2e8f0; font-size:11px;'>Act: <b>{act_v}/{MAX_CONCURRENT_TRADES}</b> | Cls: <b>{tot_v}</b> ({win_v}W/{loss_v}L) | WR: <b>{wr_v:.0f}%</b></span><br>"
                    f"<span style='color:{day_col}; font-size:10px;'>Today (UTC): <b>{d_lock['today_net']:+.2f}$</b> | SL: <b>{d_lock['consec_sl']}/{DAILY_MAX_CONSEC_SL}</b></span>"
                    f"</div>",
                    unsafe_allow_html=True
                )

    if overlap_rows:
        st.warning(f"⚠️ **تنبيه تداخل العملات المفتوحة ({len(overlap_rows)} عملة مشتركة — للمراقبة فقط بدون منع الدخول):**")
        st.dataframe(overlap_rows, use_container_width=True, hide_index=True)

    filter_badge = f" (من تاريخ {active_filter_date})" if active_filter_date else " (كل التاريخ)"

    st.markdown("---")
    st.markdown(f"### 🏆 Strategy Comparison & Winner Verdict{filter_badge}")
    readiness_df = build_strategy_readiness_df(
        st.session_state.bot_data,
        start_date=active_filter_date,
        target_sample=target_sample_size,
        overlap_notes=overlap_notes,
        start_cap=start_cap,
        trade_margin=trade_margin,
        daily_locks=daily_locks,
    )
    st.dataframe(readiness_df, use_container_width=True, hide_index=True)

    st.markdown("---")
    tabs = st.tabs([
        f"⚡ Breakout (${bals['breakout']:.2f})",
        f"📈 Pullback (${bals['pullback']:.2f})",
        f"🔄 Range (${bals['range']:.2f})",
        f"🚀 Scalp 15m (${bals['scalp']:.2f})",
        f"🧠 Smart (${bals['smart']:.2f})",
        f"🌊 Supertrend (${bals['supertrend']:.2f})",
        f"🕒 Session (${bals['session']:.2f})",
        f"🎯 Extreme (${bals['extreme']:.2f})",
    ])

    for tab_obj, k in zip(tabs, ACTIVE_STRATEGIES):
        with tab_obj:
            render_arena_tab(
                states[k], k, live_prices, radars[k], trade_margin, trade_leverage, per_trade_shared, daily_locks[k]
            )

    st.markdown("---")
    col_dir, col_sym = st.columns(2)
    with col_dir:
        st.markdown(f"### ↕️ LONG vs SHORT Breakdown{filter_badge}")
        st.dataframe(build_side_breakdown_df(st.session_state.bot_data, start_date=active_filter_date), use_container_width=True, hide_index=True)
    with col_sym:
        st.markdown(f"### 🪙 Performance by Coin{filter_badge}")
        st.dataframe(build_symbol_breakdown_df(st.session_state.bot_data, start_date=active_filter_date), use_container_width=True, hide_index=True)

    st.markdown("---")
    st.markdown(f"### 📅 Daily Performance Tracker{filter_badge}")
    daily_df = build_daily_performance_df(st.session_state.bot_data, start_date=active_filter_date)
    st.dataframe(daily_df, use_container_width=True, hide_index=True)


live_arena_dashboard()
