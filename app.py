import streamlit as st
import ccxt
import pandas as pd
import numpy as np
import requests
import time
import json
import os
from datetime import datetime, timezone, timedelta

try:
    from zoneinfo import ZoneInfo
    CAIRO_TZ = ZoneInfo("Africa/Cairo")
except Exception:
    CAIRO_TZ = timezone(timedelta(hours=2))

def now_cairo():
    return datetime.now(CAIRO_TZ)

# ==========================================
# 1. إعدادات الشاشة والربط السحابي (JSONBin)
# ==========================================
st.set_page_config(page_title="3-Strategy Crypto Arena (5x)", layout="wide")
st.title("⚔️ Sniper Bot — Active Strategies Arena (5x ATR + Dual TP)")

JSONBIN_BIN_ID = st.secrets.get("6b02bc93ffd5d16053d55d5d")
JSONBIN_API_KEY = st.secrets.get("$2a$10$Y2gG93ZSPm0TetpeSZzUJOjJejPRL42P17olP0s3edOSXMlmWCkFi")

# ==========================================
# 2. إعدادات عقود الفيوتشرز والعمولة والذاكرة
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

ACTIVE_STRATEGIES = ['breakout', 'pullback', 'range']
ALL_KNOWN_KEYS = ['breakout', 'smc', 'range', 'pullback']

DATA_FILE = 'trades_data_arena.json'
OKX_ROUND_TRIP_FEE = 0.001  # 0.05% دخول + 0.05% خروج
MAX_CONCURRENT_TRADES = 2   # حد أقصى صفقتين مفتوحتين لكل استراتيجية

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

def clean_sym(sym):
    return sym.replace(":USDT", "")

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
    return (
        JSONBIN_BIN_ID and "YOUR_" not in JSONBIN_BIN_ID
        and JSONBIN_API_KEY and "YOUR_" not in JSONBIN_API_KEY
    )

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
            upgraded_active = {}
            for k, v in st_obj.get('active_trades', {}).items():
                new_k = k if ":USDT" in k else f"{k}:USDT"
                upgraded_active[new_k] = v
            st_obj['active_trades'] = upgraded_active

            upgraded_cd = {}
            for k, v in st_obj.get('cooldowns', {}).items():
                new_k = k if ":USDT" in k else f"{k}:USDT"
                upgraded_cd[new_k] = v
            st_obj['cooldowns'] = upgraded_cd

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
            return False, err_msg
    except Exception as e:
        err_msg = str(e)
        st.session_state['cloud_sync_error'] = err_msg
        return False, err_msg

def load_data():
    local_data = None
    if os.path.exists(DATA_FILE):
        try:
            with open(DATA_FILE, 'r', encoding='utf-8') as f:
                local_data = normalize_data(json.load(f))
        except Exception:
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
        except Exception as e:
            st.session_state['cloud_sync_error'] = str(e)

    if local_data and cloud_data:
        if local_data.get('last_updated', 0.0) > cloud_data.get('last_updated', 0.0):
            push_to_cloud(local_data)
            return local_data
        else:
            try:
                with open(DATA_FILE, 'w', encoding='utf-8') as f:
                    json.dump(cloud_data, f, ensure_ascii=False, indent=4)
            except Exception:
                pass
            return cloud_data
    elif local_data:
        push_to_cloud(local_data)
        return local_data
    elif cloud_data:
        try:
            with open(DATA_FILE, 'w', encoding='utf-8') as f:
                json.dump(cloud_data, f, ensure_ascii=False, indent=4)
        except Exception:
            pass
        return cloud_data

    return get_default_data(20.0)

def save_data():
    data = st.session_state.bot_data
    data['last_updated'] = time.time()
    try:
        with open(DATA_FILE, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=4)
    except Exception:
        pass
    push_to_cloud(data)

if 'last_cloud_sync' not in st.session_state:
    st.session_state['last_cloud_sync'] = None
if 'cloud_sync_error' not in st.session_state:
    st.session_state['cloud_sync_error'] = None
if 'data_loaded' not in st.session_state:
    st.session_state.bot_data = load_data()
    st.session_state.data_loaded = True

# ==========================================
# 3. الاتصال بمنصة OKX وحساب المؤشرات + ATR
# ==========================================
@st.cache_resource
def get_exchange():
    return ccxt.okx({
        'enableRateLimit': True,
        'options': {'defaultType': 'swap'}
    })

try:
    exchange = get_exchange()
except Exception as e:
    st.error(f"Error connecting to OKX: {e}")

def fetch_all_live_prices(symbols):
    prices = {}
    try:
        tickers = exchange.fetch_tickers(symbols)
        for sym in symbols:
            if sym in tickers and tickers[sym].get('last') is not None:
                prices[sym] = float(tickers[sym]['last'])
    except Exception:
        for sym in symbols:
            try:
                prices[sym] = float(exchange.fetch_ticker(sym)['last'])
            except Exception:
                pass
    return prices

@st.cache_data(ttl=60)
def fetch_ohlcv_df(symbol, timeframe, limit=200):
    try:
        bars = exchange.fetch_ohlcv(symbol, timeframe, limit=limit)
        df = pd.DataFrame(bars, columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
        for col in ['open', 'high', 'low', 'close', 'volume']:
            df[col] = pd.to_numeric(df[col], errors='coerce')

        df['EMA20'] = df['close'].ewm(span=20, adjust=False).mean()
        df['EMA50'] = df['close'].ewm(span=50, adjust=False).mean()

        delta = df['close'].diff()
        gain = delta.clip(lower=0).ewm(alpha=1/14, adjust=False).mean()
        loss = (-delta.clip(upper=0)).ewm(alpha=1/14, adjust=False).mean()
        rs = gain / loss.replace(0, np.nan)
        df['RSI'] = (100 - (100 / (1 + rs))).fillna(50.0)

        # حساب مؤشر ATR (14)
        prev_close = df['close'].shift(1)
        tr = pd.concat([
            df['high'] - df['low'],
            (df['high'] - prev_close).abs(),
            (df['low'] - prev_close).abs()
        ], axis=1).max(axis=1)
        df['ATR14'] = tr.ewm(alpha=1/14, adjust=False).mean()

        bb_mid = df['close'].rolling(20).mean()
        bb_std = df['close'].rolling(20).std()
        df['BB_MID'] = bb_mid
        df['BB_UPPER'] = bb_mid + (2.0 * bb_std)
        df['BB_LOWER'] = bb_mid - (2.0 * bb_std)
        df['BB_WIDTH'] = ((df['BB_UPPER'] - df['BB_LOWER']) / bb_mid.replace(0, np.nan)).fillna(0.05)

        df['VOL_SMA20'] = df['volume'].rolling(20).mean().fillna(df['volume'])

        return df
    except Exception:
        return None

def get_btc_regime(df_btc_1h):
    if df_btc_1h is None or len(df_btc_1h) < 60:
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
# 4. منطق الاستراتيجيات النشطة
# ==========================================
def evaluate_breakout_signal(df_15m, df_1h, btc_regime):
    if df_15m is None or df_1h is None or len(df_15m) < 60 or len(df_1h) < 60:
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
    is_squeezed = recent_min_width <= 0.038

    vol_ratio = (vol / vol_avg) if vol_avg > 0 else 0.0
    candle_range = max(h - l, 1e-9)
    body_ratio = abs(c - o) / candle_range

    h1_close = float(df_1h['close'].iloc[-2])
    h1_ema20 = float(df_1h['EMA20'].iloc[-2])
    h1_ema50 = float(df_1h['EMA50'].iloc[-2])

    if not is_squeezed:
        return 'NONE', 0.0, f"😴 No Squeeze (BB {recent_min_width*100:.1f}% > 3.8%)"

    if vol_ratio < 1.3:
        return 'NONE', 0.0, f"👀 Squeezed ({recent_min_width*100:.1f}%) — Low Vol ({vol_ratio:.1f}x < 1.3x)"

    if c > box_up and c > o:
        if body_ratio < 0.50:
            return 'NONE', 0.0, f"🕯️ Weak LONG Break Body ({body_ratio*100:.0f}% < 50%)"
        if not (50 <= rsi <= 75):
            return 'NONE', 0.0, f"📊 LONG RSI Out of Range ({rsi:.1f})"
        if not (h1_close > h1_ema50 and h1_close > h1_ema20):
            return 'NONE', 0.0, "🛡️ LONG Blocked: Weak 1H Trend"
        if btc_regime != 'BULLISH':
            return 'NONE', 0.0, "🛡️ LONG Blocked: BTC Not Strongly Bullish"
        score = vol_ratio + body_ratio
        return 'BUY', score, f"⚡ Breakout BUY (Vol {vol_ratio:.1f}x | Body {body_ratio*100:.0f}%)"

    if c < box_low and c < o:
        if body_ratio < 0.45:
            return 'NONE', 0.0, f"🕯️ Weak Break Body ({body_ratio*100:.0f}% < 45%)"
        if not (24 <= rsi <= 54):
            return 'NONE', 0.0, f"📊 RSI Out of Range ({rsi:.1f})"
        if h1_close >= h1_ema50:
            return 'NONE', 0.0, "🛡️ Blocked by 1H Uptrend"
        if btc_regime == 'BULLISH':
            return 'NONE', 0.0, "🛡️ Blocked by BTC Bullish"
        score = vol_ratio + body_ratio
        return 'SELL', score, f"⚡ Breakout SELL (Vol {vol_ratio:.1f}x | Body {body_ratio*100:.0f}%)"

    return 'NONE', 0.0, f"👀 Vol Ready ({vol_ratio:.1f}x) — Inside Box (${box_low:.4f}–${box_up:.4f})"

def evaluate_range_signal(df_15m, df_1h, btc_regime):
    if df_15m is None or df_1h is None or len(df_15m) < 60 or len(df_1h) < 60:
        return 'NONE', 0.0, "⏳ Loading Data"

    h1_close = float(df_1h['close'].iloc[-2])
    h1_ema20 = float(df_1h['EMA20'].iloc[-2])
    h1_ema50 = float(df_1h['EMA50'].iloc[-2])

    h1_bull = (h1_close > h1_ema50) and (h1_ema20 > h1_ema50)
    h1_bear = (h1_close < h1_ema50) and (h1_ema20 < h1_ema50)

    if h1_bull or h1_bear:
        trend_txt = "1H Bull" if h1_bull else "1H Bear"
        return 'NONE', 0.0, f"⏸️ Trending ({trend_txt}) — Range Mode Paused"

    c = float(df_15m['close'].iloc[-2])
    o = float(df_15m['open'].iloc[-2])
    h = float(df_15m['high'].iloc[-2])
    l = float(df_15m['low'].iloc[-2])
    rsi = float(df_15m['RSI'].iloc[-2])

    bb_up = float(df_15m['BB_UPPER'].iloc[-2])
    bb_low = float(df_15m['BB_LOWER'].iloc[-2])
    bb_width = float(df_15m['BB_WIDTH'].iloc[-2])

    vol = float(df_15m['volume'].iloc[-2])
    vol_avg = float(df_15m['VOL_SMA20'].iloc[-2])
    vol_ratio = (vol / vol_avg) if vol_avg > 0 else 0.0

    candle_range = max(h - l, 1e-9)
    body_ratio = abs(c - o) / candle_range

    if vol_ratio > 1.25:
        return 'NONE', 0.0, f"⚠️ High Vol Spike ({vol_ratio:.1f}x) — Avoid Fade"

    if not (0.012 <= bb_width <= 0.075):
        return 'NONE', 0.0, f"📏 Range Width Out ({bb_width*100:.1f}%)"

    if l <= (bb_low * 1.0015) and c > bb_low and c > o and body_ratio >= 0.40 and rsi <= 33:
        if btc_regime != 'BULLISH':
            return 'NONE', 0.0, "🛡️ LONG Blocked: BTC Not Bullish"
        score = (50.0 - rsi) + body_ratio
        return 'BUY', score, f"🔄 Range Bounce BUY (RSI {rsi:.1f} | Body {body_ratio*100:.0f}%)"

    if h >= (bb_up * 0.9985) and c < bb_up and c < o and body_ratio >= 0.30 and rsi >= 64:
        if btc_regime == 'BULLISH':
            return 'NONE', 0.0, "🛡️ Blocked by BTC Bullish"
        score = (rsi - 50.0) + body_ratio
        return 'SELL', score, f"🔄 Range Bounce SELL (RSI {rsi:.1f} | Body {body_ratio*100:.0f}%)"

    return 'NONE', 0.0, f"👀 1H Neutral — Waiting Band Touch (${bb_low:.4f}–${bb_up:.4f})"

def evaluate_pullback_signal(df_15m, df_1h, btc_regime):
    if df_15m is None or df_1h is None or len(df_15m) < 60 or len(df_1h) < 60:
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
    ema20 = float(df_15m['EMA20'].iloc[-2])
    rsi = float(df_15m['RSI'].iloc[-2])
    vol = float(df_15m['volume'].iloc[-2])
    vol_avg = float(df_15m['VOL_SMA20'].iloc[-2])
    vol_ratio = (vol / vol_avg) if vol_avg > 0 else 0.0

    candle_range = max(h - l, 1e-9)
    body_ratio = abs(c - o) / candle_range

    if h1_bull:
        if btc_regime != 'BULLISH':
            return 'NONE', 0.0, "🛡️ LONG Blocked: BTC Not Bullish"
        touched_ema = l <= (ema20 * 1.0015) and c > (ema20 * 1.001)
        if touched_ema and c > o and body_ratio >= 0.42 and vol_ratio >= 1.15 and 46 <= rsi <= 62:
            score = (65.0 - abs(rsi - 52.0)) + body_ratio
            return 'BUY', score, f"📈 EMA20 Pullback BUY (RSI {rsi:.1f} | Vol {vol_ratio:.1f}x)"
        return 'NONE', 0.0, f"👀 1H Bull — Watching Confirmed Pullback ~ ${ema20:.4f}"

    if h1_bear:
        if btc_regime == 'BULLISH':
            return 'NONE', 0.0, "🛡️ Blocked by BTC Bullish"
        touched_ema = h >= (ema20 * 0.9975) and c < ema20
        if touched_ema and c < o and body_ratio >= 0.30 and 38 <= rsi <= 60:
            score = (65.0 - abs(rsi - 50.0)) + body_ratio
            return 'SELL', score, f"📉 EMA20 Pullback SELL (RSI {rsi:.1f} | Body {body_ratio*100:.0f}%)"
        return 'NONE', 0.0, f"👀 1H Bear — Watching Pullback ~ ${ema20:.4f}"

    return 'NONE', 0.0, "⏳ Waiting Pullback"

# ==========================================
# 5. دوال الإدارة والتحديث والأرشفة التلقائية (Dual TP)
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
    wins = sum(1 for t in closed if t.get('net_pnl_usd', 0.0) > 0.005)
    losses = sum(1 for t in closed if t.get('net_pnl_usd', 0.0) < -0.005)
    win_rate = (wins / total * 100) if total > 0 else 0.0
    active_count = len(state['active_trades'])
    return total, wins, losses, win_rate, active_count

def _extract_weekday_from_str(dt_str):
    if not dt_str or dt_str == "N/A":
        return None
    for fmt in ("%Y-%m-%d %I:%M:%S %p", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(dt_str.strip(), fmt).strftime("%A")
        except ValueError:
            continue
    return None

def build_daily_performance_df(bot_data):
    stats = {
        day: {"trades": 0, "wins": 0, "losses": 0, "be": 0, "net_usd": 0.0}
        for day in DAY_ORDER
    }

    for strat_key in ACTIVE_STRATEGIES:
        state = bot_data.get(strat_key, {})
        for ct in state.get("closed_trades", []):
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

def update_strategy_trades(state, live_prices, default_margin, default_lev):
    """تحديث الصفقات المفتوحة بنظام الهدفين (TP1 50% + TP2 50%) والأرشفة التلقائية"""
    changed = False
    for sym, trade in list(state['active_trades'].items()):
        if sym not in live_prices or live_prices[sym] is None:
            continue

        live_price = live_prices[sym]
        side = trade.get('side', 'BUY')
        margin = trade.get('margin', default_margin)
        lev = trade.get('leverage', default_lev)
        full_pos_size = margin * lev
        entry = trade['entry']

        # التوافق مع الصفقات القديمة ذات الهدف الواحد والصفقات الجديدة ذات الهدفين
        tp1_price = trade.get('tp1', trade.get('tp'))
        tp2_price = trade.get('tp2', trade.get('tp'))
        tp1_pct = trade.get('tp1_pct', trade.get('tp_pct', 2.20))
        tp2_pct = trade.get('tp2_pct', trade.get('tp_pct', 2.20))
        sl_pct = trade.get('sl_pct', 1.10)
        tp1_hit = trade.get('tp1_hit', False)
        is_dual = ('tp1' in trade and 'tp2' in trade)

        if side == 'BUY':
            tp1_reached = live_price >= tp1_price
            tp2_reached = live_price >= tp2_price
            sl_hit = live_price <= trade['sl']
        else:
            tp1_reached = live_price <= tp1_price
            tp2_reached = live_price <= tp2_price
            sl_hit = live_price >= trade['sl']

        # 1. التحقق من ضرب الهدف الأول (TP1) للصفقات ذات الهدفين
        if is_dual and not tp1_hit and tp1_reached and not sl_hit:
            half_pos = full_pos_size * 0.5
            gross_tp1 = half_pos * (tp1_pct / 100.0)
            fee_tp1 = half_pos * OKX_ROUND_TRIP_FEE
            net_tp1 = gross_tp1 - fee_tp1

            state['realized_pnl'] += net_tp1
            trade['tp1_hit'] = True
            trade['tp1_realized_usd'] = net_tp1
            trade['be_locked'] = True
            # تأمين النصف المتبقي عند نقطة الدخول (+0.18%)
            if side == 'BUY':
                trade['sl'] = entry * 1.0018
            else:
                trade['sl'] = entry * 0.9982
            tp1_hit = True
            changed = True

        # 2. التحقق من الإغلاق الكامل (TP2 أو Stop Loss)
        if tp2_reached or sl_hit:
            close_time_str = now_cairo().strftime('%Y-%m-%d %I:%M:%S %p')
            duration_str = format_duration(time.time() - trade.get('open_timestamp', time.time()))

            rem_fraction = 0.5 if (is_dual and tp1_hit) else 1.0
            rem_pos = full_pos_size * rem_fraction
            prior_tp1_usd = trade.get('tp1_realized_usd', 0.0) if (is_dual and tp1_hit) else 0.0

            if tp2_reached and not sl_hit:
                close_p = tp2_price
                pnl_pct = tp2_pct
                close_reason = f"🚀 Full Dual Target Hit (TP1 +{tp1_pct:.2f}% & TP2 +{tp2_pct:.2f}%)" if is_dual else f"🚀 Target Hit (+{tp2_pct:.2f}%)"
                cooldown_mins = 60
            else:
                close_p = trade['sl']
                if side == 'BUY':
                    pnl_pct = ((close_p - entry) / entry) * 100.0
                else:
                    pnl_pct = ((entry - close_p) / entry) * 100.0

                if is_dual and tp1_hit:
                    close_reason = f"🎯 TP1 Secured (+{tp1_pct:.2f}%) + 🛡️ TP2 Breakeven Exit"
                    cooldown_mins = 60
                elif trade.get('be_locked', False):
                    close_reason = "🛡️ Breakeven Exit (Risk-Free)"
                    cooldown_mins = 60
                else:
                    close_reason = f"🛑 Stop Loss Hit (-{sl_pct:.2f}%)"
                    cooldown_mins = 240

            gross_rem = rem_pos * (pnl_pct / 100.0)
            fee_rem = rem_pos * OKX_ROUND_TRIP_FEE
            net_rem_usd = gross_rem - fee_rem

            state['realized_pnl'] += net_rem_usd
            total_trade_net_usd = prior_tp1_usd + net_rem_usd
            total_roi_pct = (total_trade_net_usd / margin) * 100.0

            state['closed_trades'].append({
                'symbol': clean_sym(sym),
                'side': side,
                'mode': f"{trade['mode']} ({lev}x) - {close_reason}",
                'entry': entry,
                'close_price': close_p,
                'net_pnl_usd': total_trade_net_usd,
                'final_pnl': total_roi_pct,
                'open_time': trade.get('open_time', 'N/A'),
                'close_time': close_time_str,
                'duration': duration_str
            })
            state['cooldowns'][sym] = time.time() + (cooldown_mins * 60)
            state['active_trades'].pop(sym, None)
            changed = True

    return changed

def scan_strategy(state, strat_type, dfs_cache, live_prices, btc_regime, margin, leverage):
    radar_rows = []
    candidates = []
    now_epoch = time.time()
    changed = False

    active_open = len(state['active_trades'])

    for sym in SYMBOLS:
        df_15m = dfs_cache.get((sym, '15m'))
        df_1h = dfs_cache.get((sym, '1h'))
        if df_15m is None or df_1h is None:
            continue

        curr_price = live_prices.get(sym, float(df_15m['close'].iloc[-1]))
        rsi_val = float(df_15m['RSI'].iloc[-2])
        atr_val = float(df_15m['ATR14'].iloc[-2])
        atr_pct = (atr_val / curr_price * 100.0) if curr_price > 0 else 0.0

        if strat_type == 'breakout':
            sig, score, raw_status = evaluate_breakout_signal(df_15m, df_1h, btc_regime)
            mode_label = "⚡ Volatility Breakout"
        elif strat_type == 'range':
            sig, score, raw_status = evaluate_range_signal(df_15m, df_1h, btc_regime)
            mode_label = "🔄 Range Reversion"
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
            "🪙 Symbol": clean_sym(sym),
            "💵 Price": f"${curr_price:.4f}",
            "📈 RSI": f"{rsi_val:.1f}",
            "🌊 ATR%": f"{atr_pct:.2f}%",
            "Status": status
        })

        if sym in state['active_trades']:
            continue
        if sym in state['cooldowns'] and now_epoch < state['cooldowns'][sym]:
            continue

        if sig in ['BUY', 'SELL']:
            # حساب SL بـ 1.5x ATR ثم TP1 عند 1.2x SL (50%) و TP2 عند 2.5x SL (50%)
            raw_sl_ratio = (atr_val * 1.5) / curr_price if curr_price > 0 else 0.011
            sl_ratio = min(max(raw_sl_ratio, 0.006), 0.025)
            tp1_ratio = sl_ratio * 1.2
            tp2_ratio = sl_ratio * 2.5

            sl_dist = curr_price * sl_ratio
            tp1_dist = curr_price * tp1_ratio
            tp2_dist = curr_price * tp2_ratio

            if sig == 'BUY':
                tp1 = curr_price + tp1_dist
                tp2 = curr_price + tp2_dist
                sl = curr_price - sl_dist
            else:
                tp1 = curr_price - tp1_dist
                tp2 = curr_price - tp2_dist
                sl = curr_price + sl_dist

            candidates.append({
                'sym': sym,
                'entry': curr_price,
                'tp1': tp1,
                'tp2': tp2,
                'sl': sl,
                'tp1_pct': tp1_ratio * 100.0,
                'tp2_pct': tp2_ratio * 100.0,
                'sl_pct': sl_ratio * 100.0,
                'side': sig,
                'mode': mode_label,
                'rank': (score, SYMBOL_PRIORITY.get(sym, 0))
            })

    slots_left = max(0, MAX_CONCURRENT_TRADES - active_open)
    if candidates and slots_left > 0:
        candidates.sort(key=lambda x: x['rank'], reverse=True)
        for best in candidates[:slots_left]:
            now_str = now_cairo().strftime('%Y-%m-%d %I:%M:%S %p')
            state['active_trades'][best['sym']] = {
                'entry': best['entry'],
                'tp1': best['tp1'],
                'tp2': best['tp2'],
                'sl': best['sl'],
                'tp1_pct': best['tp1_pct'],
                'tp2_pct': best['tp2_pct'],
                'sl_pct': best['sl_pct'],
                'tp1_hit': False,
                'tp1_realized_usd': 0.0,
                'mode': best['mode'],
                'side': best['side'],
                'open_time': now_str,
                'open_timestamp': time.time(),
                'be_locked': False,
                'margin': margin,
                'leverage': leverage
            }
            changed = True

    return radar_rows, changed

def render_arena_tab(state, strat_key, live_prices, radar_rows, default_margin, default_lev):
    st.markdown(f"### 🟢 Active Trades (Max {MAX_CONCURRENT_TRADES} Concurrent)")
    if not state['active_trades']:
        st.info("No active trades right now. Waiting for high-probability setup...")

    for sym, trade in list(state['active_trades'].items()):
        live_price = live_prices.get(sym, trade['entry'])
        side = trade.get('side', 'BUY')
        margin = trade.get('margin', default_margin)
        lev = trade.get('leverage', default_lev)
        full_pos_size = margin * lev

        is_dual = ('tp1' in trade and 'tp2' in trade)
        tp1_hit = trade.get('tp1_hit', False)
        prior_tp1_usd = trade.get('tp1_realized_usd', 0.0) if (is_dual and tp1_hit) else 0.0
        rem_fraction = 0.5 if (is_dual and tp1_hit) else 1.0
        active_pos_size = full_pos_size * rem_fraction

        price_pnl_pct = ((live_price - trade['entry']) / trade['entry'] * 100.0) if side == 'BUY' else ((trade['entry'] - live_price) / trade['entry'] * 100.0)
        floating_rem_usd = (active_pos_size * (price_pnl_pct / 100.0)) - (active_pos_size * OKX_ROUND_TRIP_FEE)
        total_est_usd = prior_tp1_usd + floating_rem_usd
        est_roi_pct = (total_est_usd / margin) * 100.0

        pnl_color = "#00ff00" if total_est_usd >= 0 else "#ff4b4b"
        side_badge = "🟢 LONG" if side == 'BUY' else "🔴 SHORT"
        tp1_badge = f" | 🎯 TP1 Hit (+${prior_tp1_usd:.2f})" if (is_dual and tp1_hit) else ""
        be_badge = " | 🛡️ BE Locked" if trade.get('be_locked', False) else ""
        duration_str = format_duration(time.time() - trade.get('open_timestamp', time.time()))
        display_sym = clean_sym(sym)

        header = f"{display_sym} | {side_badge} ({lev}x){tp1_badge}{be_badge} | Total Net: ${total_est_usd:+.2f} ({est_roi_pct:+.1f}%)"

        with st.expander(header, expanded=True):
            if is_dual:
                tp1_pct = trade.get('tp1_pct', 1.32)
                tp2_pct = trade.get('tp2_pct', 2.75)
                sl_pct = trade.get('sl_pct', 1.10)
                tp1_status = f"✅ Secured (+${prior_tp1_usd:.2f})" if tp1_hit else "⏳ Pending (50% Size)"
                targets_md = f"""
                - **🎯 TP1 (+{tp1_pct:.2f}% — 50%):** ${trade['tp1']:.4f} ({tp1_status})
                - **🚀 TP2 (+{tp2_pct:.2f}% — 50%):** ${trade['tp2']:.4f}
                - <span style='color:#ff4b4b'>**🛑 Dynamic Stop Loss (-{sl_pct:.2f}%):** ${trade['sl']:.4f}</span>
                """
            else:
                tp_pct = trade.get('tp_pct', 2.20)
                sl_pct = trade.get('sl_pct', 1.10)
                targets_md = f"""
                - **🚀 Target (+{tp_pct:.2f}%):** ${trade.get('tp', 0):.4f}
                - <span style='color:#ff4b4b'>**🛑 Stop Loss (-{sl_pct:.2f}%):** ${trade['sl']:.4f}</span>
                """

            st.markdown(f"""
            - **Side:** {side_badge} | **Full Margin:** ${margin:.2f} × **{lev}x** = **${full_pos_size:.2f}** {'(50% Active Now)' if (is_dual and tp1_hit) else ''}
            - **Entry:** ${trade['entry']:.4f} | **Live:** ${live_price:.4f}
            - **Total Net PnL (After Fees):** <span style='color:{pnl_color}'><b>${total_est_usd:+.2f} ({est_roi_pct:+.1f}% ROI)</b></span>
            - **🕒 Opened (Cairo):** {trade.get('open_time', 'N/A')} | **⏳ Duration:** {duration_str}
            {targets_md}
            """, unsafe_allow_html=True)

            if st.button(f"Manual Close {display_sym}", key=f"close_{strat_key}_{sym}"):
                close_time_str = now_cairo().strftime('%Y-%m-%d %I:%M:%S %p')
                state['realized_pnl'] += floating_rem_usd
                state['closed_trades'].append({
                    'symbol': display_sym,
                    'side': side,
                    'mode': f"{trade['mode']} ({lev}x) - Manual Close",
                    'entry': trade['entry'],
                    'close_price': live_price,
                    'net_pnl_usd': total_est_usd,
                    'final_pnl': est_roi_pct,
                    'open_time': trade.get('open_time', 'N/A'),
                    'close_time': close_time_str,
                    'duration': duration_str
                })
                state['cooldowns'][sym] = time.time() + (60 * 60)
                state['active_trades'].pop(sym, None)
                save_data()
                st.rerun()

    st.markdown("---")
    st.markdown("### 📁 Closed Trades History (Auto-Archived)")
    if not state['closed_trades']:
        st.info("No closed trades in archive yet.")
    else:
        for idx, ct in enumerate(reversed(list(state['closed_trades']))):
            orig_idx = len(state['closed_trades']) - 1 - idx
            net_usd = ct.get('net_pnl_usd', 0.0)
            c_color = "#00ff00" if net_usd >= 0 else "#ff4b4b"
            with st.expander(f"Closed: {clean_sym(ct['symbol'])} | {ct['side']} | Net: ${net_usd:+.2f} ({ct['final_pnl']:+.1f}%)"):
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
st.sidebar.markdown("### ⚙️ Active Arena Settings (ATR + Dual TP)")
if is_cloud_configured():
    if st.session_state.get('cloud_sync_error'):
        st.sidebar.warning(f"⚠️ Cloud Sync Issue: {st.session_state['cloud_sync_error']}")
    else:
        sync_t = st.session_state.get('last_cloud_sync') or "Ready"
        st.sidebar.success(f"☁️ Cloud Memory: Synced ({sync_t})")
else:
    st.sidebar.info("💾 Local Storage Mode (Configure st.secrets for JSONBin)")

if st.sidebar.button("☁️ Force Cloud Sync Now"):
    save_data()
    st.rerun()

st.sidebar.caption("🌊 SL = 1.5x ATR (0.6%–2.5%)")
st.sidebar.caption("🎯 TP1 = 1.2x SL (50%) + BE Lock | 🚀 TP2 = 2.5x SL (50%)")
st.sidebar.caption("🚫 SMC Disabled | Live Futures (:USDT) Feed")

trade_margin = st.sidebar.number_input("Margin / Trade ($):", min_value=1.0, value=5.0, step=0.5)
trade_leverage = st.sidebar.slider("Leverage (x):", min_value=1, max_value=20, value=5)

st.sidebar.markdown("---")
start_cap = st.sidebar.number_input("Starting Capital per Strategy ($):", min_value=5.0, value=20.0, step=1.0)

if st.sidebar.button("🔄 Reset Active Strategies"):
    st.session_state.bot_data = get_default_data(start_cap)
    save_data()
    st.sidebar.success("Active strategies reset to equal starting capital!")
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

    df_btc_1h = fetch_ohlcv_df('BTC/USDT:USDT', '1h', limit=200)
    btc_regime, btc_price = get_btc_regime(df_btc_1h)
    btc_badge = "🟢 BULLISH" if btc_regime == 'BULLISH' else ("🔴 BEARISH" if btc_regime == 'BEARISH' else "🟡 NEUTRAL")
    st.info(f"🛡️ **BTC Futures Guard (1H):** BTC is **{btc_badge}** (${btc_price:,.1f}) — Strict LONG confirmation active; blocking counter-trend entries.")

    live_prices = fetch_all_live_prices(SYMBOLS)

    dfs_cache = {}
    for sym in SYMBOLS:
        dfs_cache[(sym, '15m')] = fetch_ohlcv_df(sym, '15m', limit=200)
        dfs_cache[(sym, '1h')] = fetch_ohlcv_df(sym, '1h', limit=200)

    c1 = update_strategy_trades(bo_state, live_prices, trade_margin, trade_leverage)
    c2 = update_strategy_trades(pb_state, live_prices, trade_margin, trade_leverage)
    c3 = update_strategy_trades(rng_state, live_prices, trade_margin, trade_leverage)

    bo_radar, c4 = scan_strategy(bo_state, 'breakout', dfs_cache, live_prices, btc_regime, trade_margin, trade_leverage)
    pb_radar, c5 = scan_strategy(pb_state, 'pullback', dfs_cache, live_prices, btc_regime, trade_margin, trade_leverage)
    rng_radar, c6 = scan_strategy(rng_state, 'range', dfs_cache, live_prices, btc_regime, trade_margin, trade_leverage)

    if any([c1, c2, c3, c4, c5, c6]):
        save_data()

    bo_tot, bo_win, bo_loss, bo_wr, bo_act = calc_stats(bo_state)
    pb_tot, pb_win, pb_loss, pb_wr, pb_act = calc_stats(pb_state)
    rng_tot, rng_win, rng_loss, rng_wr, rng_act = calc_stats(rng_state)

    bo_bal = bo_state['realized_pnl']
    pb_bal = pb_state['realized_pnl']
    rng_bal = rng_state['realized_pnl']

    bo_net = bo_bal - start_cap
    pb_net = pb_bal - start_cap
    rng_net = rng_bal - start_cap

    max_bal = max(bo_bal, pb_bal, rng_bal)
    bo_crown = " 🏆 Leading" if (bo_bal == max_bal and bo_bal > start_cap) else ""
    pb_crown = " 🏆 Leading" if (pb_bal == max_bal and pb_bal > start_cap) else ""
    rng_crown = " 🏆 Leading" if (rng_bal == max_bal and rng_bal > start_cap) else ""

    st.markdown("### 📊 Live Scoreboard (ATR + Dual TP)")
    col1, col2, col3 = st.columns(3)
    with col1:
        b_col = "#00ff00" if bo_net >= 0 else "#ff4b4b"
        st.markdown(
            f"<div style='padding:14px; border-radius:10px; background-color:#1e2129; color:#ffffff; border-left: 5px solid #f39c12;'>"
            f"<b style='font-size:15px;'>⚡ 1. Volatility Breakout{bo_crown}</b><br>"
            f"<span style='font-size:26px; color:{b_col}; font-weight:bold;'>${bo_bal:.2f}</span> "
            f"<span style='color:{b_col}; font-size:14px;'>({bo_net:+.2f}$)</span><br>"
            f"<span style='color:#e2e8f0; font-size:12px;'>Active: <b>{bo_act}/{MAX_CONCURRENT_TRADES}</b> | Closed: <b>{bo_tot}</b> ({bo_win}W / {bo_loss}L) | WR: <b>{bo_wr:.0f}%</b></span>"
            f"</div>",
            unsafe_allow_html=True
        )

    with col2:
        p_col = "#00ff00" if pb_net >= 0 else "#ff4b4b"
        st.markdown(
            f"<div style='padding:14px; border-radius:10px; background-color:#1e2129; color:#ffffff; border-left: 5px solid #2ecc71;'>"
            f"<b style='font-size:15px;'>📈 2. Trend Pullback{pb_crown}</b><br>"
            f"<span style='font-size:26px; color:{p_col}; font-weight:bold;'>${pb_bal:.2f}</span> "
            f"<span style='color:{p_col}; font-size:14px;'>({pb_net:+.2f}$)</span><br>"
            f"<span style='color:#e2e8f0; font-size:12px;'>Active: <b>{pb_act}/{MAX_CONCURRENT_TRADES}</b> | Closed: <b>{pb_tot}</b> ({pb_win}W / {pb_loss}L) | WR: <b>{pb_wr:.0f}%</b></span>"
            f"</div>",
            unsafe_allow_html=True
        )

    with col3:
        r_col = "#00ff00" if rng_net >= 0 else "#ff4b4b"
        st.markdown(
            f"<div style='padding:14px; border-radius:10px; background-color:#1e2129; color:#ffffff; border-left: 5px solid #9b59b6;'>"
            f"<b style='font-size:15px;'>🔄 3. Range Reversion{rng_crown}</b><br>"
            f"<span style='font-size:26px; color:{r_col}; font-weight:bold;'>${rng_bal:.2f}</span> "
            f"<span style='color:{r_col}; font-size:14px;'>({rng_net:+.2f}$)</span><br>"
            f"<span style='color:#e2e8f0; font-size:12px;'>Active: <b>{rng_act}/{MAX_CONCURRENT_TRADES}</b> | Closed: <b>{rng_tot}</b> ({rng_win}W / {rng_loss}L) | WR: <b>{rng_wr:.0f}%</b></span>"
            f"</div>",
            unsafe_allow_html=True
        )

    st.markdown("---")
    tab1, tab2, tab3 = st.tabs([
        f"⚡ Volatility Breakout (${bo_bal:.2f})",
        f"📈 Trend Pullback (${pb_bal:.2f})",
        f"🔄 Range Reversion (${rng_bal:.2f})"
    ])

    with tab1:
        render_arena_tab(bo_state, 'breakout', live_prices, bo_radar, trade_margin, trade_leverage)

    with tab2:
        render_arena_tab(pb_state, 'pullback', live_prices, pb_radar, trade_margin, trade_leverage)

    with tab3:
        render_arena_tab(rng_state, 'range', live_prices, rng_radar, trade_margin, trade_leverage)

    st.markdown("---")
    st.markdown("### 📅 Daily Performance Tracker (Active Strategies)")
    daily_df = build_daily_performance_df(st.session_state.bot_data)
    st.dataframe(daily_df, use_container_width=True, hide_index=True)

live_arena_dashboard()
