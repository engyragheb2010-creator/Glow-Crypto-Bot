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
st.set_page_config(page_title="4-Strategy Crypto Arena (5x)", layout="wide")
st.title("⚔️ SMC Sniper Bot — 4-Strategy Arena (5x)")

JSONBIN_BIN_ID = "6b02bc93ffd5d16053d55d5d"
JSONBIN_API_KEY = "$2a$10$Y2gG93ZSPm0TetpeSZzUJOjJejPRL42P17olP0s3edOSXMlmWCkFi"

# ==========================================
# 2. إعدادات العملات والعمولة والذاكرة السحابية
# ==========================================
SYMBOLS = ['SUI/USDT', 'SOL/USDT', 'AVAX/USDT', 'NEAR/USDT', 'BNB/USDT', 'ETH/USDT']
SYMBOL_PRIORITY = {
    'SUI/USDT': 6,
    'SOL/USDT': 5,
    'AVAX/USDT': 4,
    'NEAR/USDT': 3,
    'BNB/USDT': 2,
    'ETH/USDT': 1
}
STRATEGY_KEYS = ['breakout', 'smc', 'range', 'pullback']
DATA_FILE = 'trades_data_arena.json'
OKX_ROUND_TRIP_FEE = 0.001  # 0.05% دخول + 0.05% خروج
MAX_CONCURRENT_TRADES = 2   # حد أقصى صفقتين مفتوحين لكل استراتيجية

def get_default_strategy_state(start_balance=20.0):
    return {
        'active_trades': {},
        'closed_trades': [],
        'cooldowns': {},
        'realized_pnl': start_balance
    }

def get_default_data(start_balance=20.0):
    return {
        'breakout': get_default_strategy_state(start_balance),
        'smc': get_default_strategy_state(start_balance),
        'range': get_default_strategy_state(start_balance),
        'pullback': get_default_strategy_state(start_balance),
        'last_updated': 0.0
    }

def is_cloud_configured():
    return (
        JSONBIN_BIN_ID and "حطي" not in JSONBIN_BIN_ID
        and JSONBIN_API_KEY and "حطي" not in JSONBIN_API_KEY
    )

def normalize_data(raw_data):
    default = get_default_data(20.0)
    if not isinstance(raw_data, dict):
        return default
    last_upd = float(raw_data.get('last_updated', 0.0) or 0.0)
    res = {'last_updated': last_upd}
    for strat_key in STRATEGY_KEYS:
        if strat_key in raw_data and isinstance(raw_data[strat_key], dict):
            st_obj = raw_data[strat_key]
            for field, val in get_default_strategy_state(20.0).items():
                if field not in st_obj:
                    st_obj[field] = val
            res[strat_key] = st_obj
        else:
            res[strat_key] = get_default_strategy_state(20.0)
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
                if not any(k in raw_rec for k in STRATEGY_KEYS):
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
# 3. الاتصال بمنصة OKX وحساب المؤشرات
# ==========================================
@st.cache_resource
def get_exchange():
    return ccxt.okx({'enableRateLimit': True})

try:
    exchange = get_exchange()
except Exception as e:
    st.error(f"Error connecting to OKX: {e}")

@st.cache_data(ttl=120)
def fetch_ohlcv_df(symbol, timeframe, limit=120):
    try:
        bars = exchange.fetch_ohlcv(symbol, timeframe, limit=limit)
        df = pd.DataFrame(bars, columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
        for col in ['open', 'high', 'low', 'close', 'volume']:
            df[col] = pd.to_numeric(df[col], errors='coerce')

        # المتوسطات المتحركة EMA
        df['EMA20'] = df['close'].ewm(span=20, adjust=False).mean()
        df['EMA50'] = df['close'].ewm(span=50, adjust=False).mean()

        # مؤشر القوة النسبية RSI(14)
        delta = df['close'].diff()
        gain = delta.clip(lower=0).ewm(alpha=1/14, adjust=False).mean()
        loss = (-delta.clip(upper=0)).ewm(alpha=1/14, adjust=False).mean()
        rs = gain / loss.replace(0, np.nan)
        df['RSI'] = (100 - (100 / (1 + rs))).fillna(50.0)

        # البولينجر باند Bollinger Bands (20, 2.0)
        bb_mid = df['close'].rolling(20).mean()
        bb_std = df['close'].rolling(20).std()
        df['BB_MID'] = bb_mid
        df['BB_UPPER'] = bb_mid + (2.0 * bb_std)
        df['BB_LOWER'] = bb_mid - (2.0 * bb_std)
        df['BB_WIDTH'] = ((df['BB_UPPER'] - df['BB_LOWER']) / bb_mid.replace(0, np.nan)).fillna(0.05)

        # متوسط الفوليوم Volume SMA(20)
        df['VOL_SMA20'] = df['volume'].rolling(20).mean().fillna(df['volume'])

        return df
    except Exception:
        return None

def get_btc_regime(df_btc_1h):
    """حارس البيتكوين الذكي: يمنع الشراء فقط لو BTC تحت EMA20 و EMA50 معاً"""
    if df_btc_1h is None or len(df_btc_1h) < 55:
        return 'NEUTRAL', 0.0
    c = float(df_btc_1h['close'].iloc[-2])
    e20 = float(df_btc_1h['EMA20'].iloc[-2])
    e50 = float(df_btc_1h['EMA50'].iloc[-2])
    if c > e20 and c > e50:
        return 'BULLISH', c
    elif c < e20 and c < e50:
        return 'BEARISH', c
    return 'NEUTRAL', c

# ==========================================
# 4. منطق الاستراتيجيات الأربع
# ==========================================
def evaluate_breakout_signal(df_15m, df_1h, btc_regime):
    """
    الاستراتيجية 1: Volatility Breakout
    اختراق صندوق الانضغاط مع فوليوم قوي وجسم شمعة واضح
    """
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
    is_squeezed = recent_min_width <= 0.038

    vol_ratio = (vol / vol_avg) if vol_avg > 0 else 0.0
    candle_range = max(h - l, 1e-9)
    body_ratio = abs(c - o) / candle_range

    h1_close = float(df_1h['close'].iloc[-2])
    h1_ema50 = float(df_1h['EMA50'].iloc[-2])

    if not is_squeezed:
        return 'NONE', 0.0, f"😴 No Squeeze (BB {recent_min_width*100:.1f}% > 3.8%)"

    if vol_ratio < 1.3:
        return 'NONE', 0.0, f"👀 Squeezed ({recent_min_width*100:.1f}%) — Low Vol ({vol_ratio:.1f}x < 1.3x)"

    if c > box_up and c > o:
        if body_ratio < 0.45:
            return 'NONE', 0.0, f"🕯️ Weak Break Body ({body_ratio*100:.0f}% < 45%)"
        if not (46 <= rsi <= 76):
            return 'NONE', 0.0, f"📊 RSI Out of Range ({rsi:.1f})"
        if h1_close <= h1_ema50:
            return 'NONE', 0.0, "🛡️ Blocked by 1H Downtrend"
        if btc_regime == 'BEARISH':
            return 'NONE', 0.0, "🛡️ Blocked by BTC Bearish"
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

def evaluate_smc_signal(df_15m, df_1h, btc_regime):
    """
    الاستراتيجية 2: SMC Liquidity Sweep
    اصطياد سحب السيولة في اتجاه فريم الساعة مع تأكيد قوة الجسم والارتداد
    """
    if df_15m is None or df_1h is None or len(df_15m) < 40 or len(df_1h) < 55:
        return 'NONE', 0.0, "⏳ Loading Data"

    c = float(df_15m['close'].iloc[-2])
    o = float(df_15m['open'].iloc[-2])
    h = float(df_15m['high'].iloc[-2])
    l = float(df_15m['low'].iloc[-2])
    rsi = float(df_15m['RSI'].iloc[-2])

    swing_low = float(df_15m['low'].iloc[-14:-2].min())
    swing_high = float(df_15m['high'].iloc[-14:-2].max())

    h1_close = float(df_1h['close'].iloc[-2])
    h1_ema20 = float(df_1h['EMA20'].iloc[-2])
    h1_ema50 = float(df_1h['EMA50'].iloc[-2])

    h1_bull = (h1_close > h1_ema50) and (h1_ema20 > h1_ema50)
    h1_bear = (h1_close < h1_ema50) and (h1_ema20 < h1_ema50)

    candle_range = max(h - l, 1e-9)
    body_ratio = abs(c - o) / candle_range
    lower_wick = min(o, c) - l
    upper_wick = h - max(o, c)

    if h1_bull:
        if btc_regime == 'BEARISH':
            return 'NONE', 0.0, "🛡️ Blocked by BTC Bearish"
        if l < swing_low and c > swing_low and c > o and (lower_wick / candle_range) >= 0.30 and body_ratio >= 0.30 and 32 <= rsi <= 66:
            wick_score = ((lower_wick / candle_range) * 10.0) + body_ratio
            return 'BUY', wick_score, f"🎯 Liquidity Sweep BUY (Body {body_ratio*100:.0f}%)"
        return 'NONE', 0.0, f"👀 1H Bull — Watching Sweep < ${swing_low:.4f}"

    elif h1_bear:
        if btc_regime == 'BULLISH':
            return 'NONE', 0.0, "🛡️ Blocked by BTC Bullish"
        if h > swing_high and c < swing_high and c < o and (upper_wick / candle_range) >= 0.30 and body_ratio >= 0.30 and 34 <= rsi <= 68:
            wick_score = ((upper_wick / candle_range) * 10.0) + body_ratio
            return 'SELL', wick_score, f"🎯 Liquidity Sweep SELL (Body {body_ratio*100:.0f}%)"
        return 'NONE', 0.0, f"👀 1H Bear — Watching Sweep > ${swing_high:.4f}"

    return 'NONE', 0.0, "🔄 1H Neutral — Wait Clear Bias"

def evaluate_range_signal(df_15m, df_1h, btc_regime):
    """
    الاستراتيجية 3: Range Reversion (BB + RSI Bounce)
    تعمل حصرياً عندما يكون السوق عرضي على فريم الساعة (1H Neutral) وبفوليوم هادي وجسم ارتداد واضح
    """
    if df_15m is None or df_1h is None or len(df_15m) < 40 or len(df_1h) < 55:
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

    # شراء ارتدادي من الحد السفلي للقناة العرضية مع تشبع بيعي وجسم شمعة واضح
    if l <= (bb_low * 1.0015) and c > bb_low and c > o and body_ratio >= 0.30 and rsi <= 36:
        if btc_regime == 'BEARISH':
            return 'NONE', 0.0, "🛡️ Blocked by BTC Bearish"
        score = (50.0 - rsi) + body_ratio
        return 'BUY', score, f"🔄 Range Bounce BUY (RSI {rsi:.1f} | Body {body_ratio*100:.0f}%)"

    # بيع ارتدادي من الحد العلوي للقناة العرضية مع تشبع شرائي وجسم شمعة واضح
    if h >= (bb_up * 0.9985) and c < bb_up and c < o and body_ratio >= 0.30 and rsi >= 64:
        if btc_regime == 'BULLISH':
            return 'NONE', 0.0, "🛡️ Blocked by BTC Bullish"
        score = (rsi - 50.0) + body_ratio
        return 'SELL', score, f"🔄 Range Bounce SELL (RSI {rsi:.1f} | Body {body_ratio*100:.0f}%)"

    return 'NONE', 0.0, f"👀 1H Neutral — Waiting Band Touch (${bb_low:.4f}–${bb_up:.4f})"

def evaluate_pullback_signal(df_15m, df_1h, btc_regime):
    """
    الاستراتيجية 4: Trend Pullback (EMA20 Bounce in Trend)
    دخول مع ترند فريم الساعة بعد تصحيح هادي يلمس EMA20 على 15m مع تأكيد شمعة ارتداد
    """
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
    ema20 = float(df_15m['EMA20'].iloc[-2])
    rsi = float(df_15m['RSI'].iloc[-2])

    candle_range = max(h - l, 1e-9)
    body_ratio = abs(c - o) / candle_range

    if h1_bull:
        if btc_regime == 'BEARISH':
            return 'NONE', 0.0, "🛡️ Blocked by BTC Bearish"
        touched_ema = l <= (ema20 * 1.0025) and c > ema20
        if touched_ema and c > o and body_ratio >= 0.30 and 40 <= rsi <= 62:
            score = (65.0 - abs(rsi - 50.0)) + body_ratio
            return 'BUY', score, f"📈 EMA20 Pullback BUY (RSI {rsi:.1f} | Body {body_ratio*100:.0f}%)"
        return 'NONE', 0.0, f"👀 1H Bull — Watching Pullback ~ ${ema20:.4f}"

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
# 5. دوال الإدارة والتحديث والإحصائيات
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
    active_count = sum(1 for t in state['active_trades'].values() if not t.get('trade_closed', False))
    return total, wins, losses, win_rate, active_count

def update_strategy_trades(state, live_prices, default_margin, default_lev):
    changed = False
    for sym, trade in list(state['active_trades'].items()):
        if sym not in live_prices or live_prices[sym] is None or trade.get('trade_closed', False):
            continue

        live_price = live_prices[sym]
        side = trade.get('side', 'BUY')
        margin = trade.get('margin', default_margin)
        lev = trade.get('leverage', default_lev)
        pos_size = margin * lev
        entry = trade['entry']

        if side == 'BUY':
            price_pnl_pct = ((live_price - entry) / entry) * 100.0
            tp_reached = live_price >= trade['tp']
            sl_hit = live_price <= trade['sl']
        else:
            price_pnl_pct = ((entry - live_price) / entry) * 100.0
            tp_reached = live_price <= trade['tp']
            sl_hit = live_price >= trade['sl']

        # تأمين الاستوب على نقطة الدخول + العمولة بمجرد الوصول لربح +1.1%
        if price_pnl_pct >= 1.10 and not trade.get('be_locked', False) and not tp_reached and not sl_hit:
            if side == 'BUY':
                trade['sl'] = entry * 1.0012
            else:
                trade['sl'] = entry * 0.9988
            trade['be_locked'] = True
            changed = True

        # إغلاق الصفقة عند الوصول للهدف الكامل (2.2%) أو الاستوب (1.1% أو Breakeven)
        if tp_reached or sl_hit:
            trade['close_time_str'] = now_cairo().strftime('%Y-%m-%d %I:%M:%S %p')
            if tp_reached and not sl_hit:
                close_p = trade['tp']
                pnl_pct = 2.20
                gross_usd = pos_size * (pnl_pct / 100.0)
                fee_usd = pos_size * OKX_ROUND_TRIP_FEE
                net_usd = gross_usd - fee_usd
                trade['close_reason'] = "🚀 Full Target Hit (+2.2%)"
                cooldown_mins = 60
            else:
                close_p = trade['sl']
                if side == 'BUY':
                    pnl_pct = ((close_p - entry) / entry) * 100.0
                else:
                    pnl_pct = ((entry - close_p) / entry) * 100.0
                gross_usd = pos_size * (pnl_pct / 100.0)
                fee_usd = pos_size * OKX_ROUND_TRIP_FEE
                net_usd = gross_usd - fee_usd
                if trade.get('be_locked', False):
                    trade['close_reason'] = "🛡️ Breakeven Exit (Risk-Free)"
                    cooldown_mins = 60
                else:
                    trade['close_reason'] = "🛑 Stop Loss Hit (-1.1%)"
                    cooldown_mins = 240

            state['realized_pnl'] += net_usd
            trade['fixed_close_price'] = close_p
            trade['fixed_net_usd'] = net_usd
            trade['fixed_roi_pct'] = (net_usd / margin) * 100.0
            trade['trade_closed'] = True
            state['cooldowns'][sym] = time.time() + (cooldown_mins * 60)
            changed = True

    return changed

def scan_strategy(state, strat_type, dfs_cache, btc_regime, margin, leverage):
    radar_rows = []
    candidates = []
    now_epoch = time.time()
    changed = False

    active_open = sum(1 for t in state['active_trades'].values() if not t.get('trade_closed', False))

    for sym in SYMBOLS:
        df_15m = dfs_cache.get((sym, '15m'))
        df_1h = dfs_cache.get((sym, '1h'))
        if df_15m is None or df_1h is None:
            continue

        curr_price = float(df_15m['close'].iloc[-1])
        rsi_val = float(df_15m['RSI'].iloc[-2])

        if strat_type == 'breakout':
            sig, score, raw_status = evaluate_breakout_signal(df_15m, df_1h, btc_regime)
            mode_label = "⚡ Volatility Breakout"
        elif strat_type == 'smc':
            sig, score, raw_status = evaluate_smc_signal(df_15m, df_1h, btc_regime)
            mode_label = "🎯 SMC Liquidity Sweep"
        elif strat_type == 'range':
            sig, score, raw_status = evaluate_range_signal(df_15m, df_1h, btc_regime)
            mode_label = "🔄 Range Reversion"
        else:
            sig, score, raw_status = evaluate_pullback_signal(df_15m, df_1h, btc_regime)
            mode_label = "📈 Trend Pullback"

        if sym in state['active_trades']:
            t_obj = state['active_trades'][sym]
            if t_obj.get('trade_closed', False):
                rem = int((state['cooldowns'].get(sym, 0) - now_epoch) // 60)
                status = f"🛌 Resting ({rem}m left)" if rem > 0 else "🔒 Closed (Archive Ready)"
            else:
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
            "📈 15m RSI": f"{rsi_val:.1f}",
            "Status": status
        })

        if sym in state['active_trades']:
            continue
        if sym in state['cooldowns'] and now_epoch < state['cooldowns'][sym]:
            continue

        if sig in ['BUY', 'SELL']:
            sl_dist = curr_price * 0.011  # 1.1% SL
            tp_dist = curr_price * 0.022  # 2.2% TP (1:2 R:R)
            if sig == 'BUY':
                tp = curr_price + tp_dist
                sl = curr_price - sl_dist
            else:
                tp = curr_price - tp_dist
                sl = curr_price + sl_dist

            candidates.append({
                'sym': sym,
                'entry': curr_price,
                'tp': tp,
                'sl': sl,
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
                'tp': best['tp'],
                'sl': best['sl'],
                'mode': best['mode'],
                'side': best['side'],
                'open_time': now_str,
                'open_timestamp': time.time(),
                'be_locked': False,
                'trade_closed': False,
                'margin': margin,
                'leverage': leverage
            }
            changed = True

    return radar_rows, changed

def render_arena_tab(state, strat_key, live_prices, radar_rows, default_margin, default_lev):
    st.markdown("### 🟢 Active Trades (Max 2 Concurrent)")
    if not state['active_trades']:
        st.info("No active trades right now. Waiting for high-probability setup...")

    for sym, trade in list(state['active_trades'].items()):
        live_price = live_prices.get(sym, trade['entry'])
        side = trade.get('side', 'BUY')
        margin = trade.get('margin', default_margin)
        lev = trade.get('leverage', default_lev)
        pos_size = margin * lev

        price_pnl_pct = ((live_price - trade['entry']) / trade['entry'] * 100.0) if side == 'BUY' else ((trade['entry'] - live_price) / trade['entry'] * 100.0)
        est_net_usd = (pos_size * (price_pnl_pct / 100.0)) - (pos_size * OKX_ROUND_TRIP_FEE)
        est_roi_pct = (est_net_usd / margin) * 100.0

        is_closed = trade.get('trade_closed', False)
        display_price = trade.get('fixed_close_price', live_price) if is_closed else live_price
        display_usd = trade.get('fixed_net_usd', est_net_usd) if is_closed else est_net_usd
        display_roi = trade.get('fixed_roi_pct', est_roi_pct) if is_closed else est_roi_pct

        pnl_color = "#00ff00" if display_usd >= 0 else "#ff4b4b"
        side_badge = "🟢 LONG" if side == 'BUY' else "🔴 SHORT"
        be_badge = " | 🛡️ Breakeven Locked" if trade.get('be_locked', False) else ""
        duration_str = format_duration(time.time() - trade.get('open_timestamp', time.time()))

        if is_closed:
            header = f"🔴 CLOSED: {sym} | {side_badge} ({lev}x) | {trade.get('close_reason', 'Closed')} | Net: ${display_usd:+.2f} ({display_roi:+.1f}%)"
        else:
            header = f"{sym} | {side_badge} ({lev}x){be_badge} | Net: ${display_usd:+.2f} ({display_roi:+.1f}%)"

        with st.expander(header, expanded=True):
            st.markdown(f"""
            - **Side:** {side_badge} | **Margin:** ${margin:.2f} × **{lev}x** = **${pos_size:.2f}**
            - **Entry:** ${trade['entry']:.4f} | **{'Close' if is_closed else 'Live'}:** ${display_price:.4f}
            - **Net PnL (After Fees):** <span style='color:{pnl_color}'><b>${display_usd:+.2f} ({display_roi:+.1f}% ROI)</b></span>
            - **🕒 Opened (Cairo):** {trade.get('open_time', 'N/A')} | **⏳ Duration:** {duration_str}
            - **🚀 Full Target (+2.2%):** ${trade['tp']:.4f}
            - <span style='color:#ff4b4b'>**🛑 Stop Loss:** ${trade['sl']:.4f}</span>
            """, unsafe_allow_html=True)

            if st.button(f"Move {sym} to Archive", key=f"arch_{strat_key}_{sym}"):
                close_time_str = trade.get('close_time_str', now_cairo().strftime('%Y-%m-%d %I:%M:%S %p'))
                state['closed_trades'].append({
                    'symbol': sym,
                    'side': side,
                    'mode': f"{trade['mode']} ({lev}x) - {trade.get('close_reason', 'Manual')}",
                    'entry': trade['entry'],
                    'close_price': display_price,
                    'net_pnl_usd': display_usd,
                    'final_pnl': display_roi,
                    'open_time': trade.get('open_time', 'N/A'),
                    'close_time': close_time_str,
                    'duration': duration_str
                })
                if not is_closed:
                    state['cooldowns'][sym] = time.time() + (60 * 60)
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
st.sidebar.markdown("### ⚙️ 4-Strategy Arena Settings")
if is_cloud_configured():
    if st.session_state.get('cloud_sync_error'):
        st.sidebar.warning(f"⚠️ Cloud Sync Issue: {st.session_state['cloud_sync_error']}")
    else:
        sync_t = st.session_state.get('last_cloud_sync') or "Ready"
        st.sidebar.success(f"☁️ Cloud Memory: Synced ({sync_t})")

if st.sidebar.button("☁️ Force Cloud Sync Now"):
    save_data()
    st.rerun()

st.sidebar.caption("🎯 Target: +2.2% (+$0.53) | SL: -1.1% (-$0.30)")
st.sidebar.caption("🛡️ Breakeven Lock at +1.1% | Max 2 Trades/Strategy")

trade_margin = st.sidebar.number_input("Margin / Trade ($):", min_value=1.0, value=5.0, step=0.5)
trade_leverage = st.sidebar.slider("Leverage (x):", min_value=1, max_value=20, value=5)

st.sidebar.markdown("---")
start_cap = st.sidebar.number_input("Starting Capital per Strategy ($):", min_value=5.0, value=20.0, step=1.0)

if st.sidebar.button("🔄 Reset All 4 Strategies ($20 Each)"):
    st.session_state.bot_data = get_default_data(start_cap)
    save_data()
    st.sidebar.success("All 4 strategies reset to equal starting capital!")
    st.rerun()

# ==========================================
# 7. لوحة التحكم الحية والمقارنة الرباعية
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
    smc_state = st.session_state.bot_data['smc']
    rng_state = st.session_state.bot_data['range']
    pb_state = st.session_state.bot_data['pullback']

    # جلب بيانات البيتكوين أولاً لحماية الاتجاه
    df_btc_1h = fetch_ohlcv_df('BTC/USDT', '1h', limit=80)
    btc_regime, btc_price = get_btc_regime(df_btc_1h)
    btc_badge = "🟢 BULLISH" if btc_regime == 'BULLISH' else ("🔴 BEARISH" if btc_regime == 'BEARISH' else "🟡 NEUTRAL")
    st.info(f"🛡️ **BTC Market Guard (1H):** BTC is **{btc_badge}** (${btc_price:,.1f}) — Blocking counter-trend entries across all 4 strategies.")

    # جلب أسعار العملات المفتوحة في أي من الاستراتيجيات الأربع
    needed_syms = (
        set(bo_state['active_trades'].keys())
        | set(smc_state['active_trades'].keys())
        | set(rng_state['active_trades'].keys())
        | set(pb_state['active_trades'].keys())
    )
    live_prices = {}
    for sym in needed_syms:
        try:
            live_prices[sym] = exchange.fetch_ticker(sym)['last']
        except Exception:
            pass

    # جلب شموع العملات الـ 6 مرة واحدة ومشاركتها بين الاستراتيجيات الأربع
    dfs_cache = {}
    for sym in SYMBOLS:
        dfs_cache[(sym, '15m')] = fetch_ohlcv_df(sym, '15m', limit=80)
        dfs_cache[(sym, '1h')] = fetch_ohlcv_df(sym, '1h', limit=80)

    c1 = update_strategy_trades(bo_state, live_prices, trade_margin, trade_leverage)
    c2 = update_strategy_trades(smc_state, live_prices, trade_margin, trade_leverage)
    c3 = update_strategy_trades(rng_state, live_prices, trade_margin, trade_leverage)
    c4 = update_strategy_trades(pb_state, live_prices, trade_margin, trade_leverage)

    bo_radar, c5 = scan_strategy(bo_state, 'breakout', dfs_cache, btc_regime, trade_margin, trade_leverage)
    smc_radar, c6 = scan_strategy(smc_state, 'smc', dfs_cache, btc_regime, trade_margin, trade_leverage)
    rng_radar, c7 = scan_strategy(rng_state, 'range', dfs_cache, btc_regime, trade_margin, trade_leverage)
    pb_radar, c8 = scan_strategy(pb_state, 'pullback', dfs_cache, btc_regime, trade_margin, trade_leverage)

    if any([c1, c2, c3, c4, c5, c6, c7, c8]):
        save_data()

    # حساب إحصائيات المقارنة
    bo_tot, bo_win, bo_loss, bo_wr, bo_act = calc_stats(bo_state)
    smc_tot, smc_win, smc_loss, smc_wr, smc_act = calc_stats(smc_state)
    rng_tot, rng_win, rng_loss, rng_wr, rng_act = calc_stats(rng_state)
    pb_tot, pb_win, pb_loss, pb_wr, pb_act = calc_stats(pb_state)

    bo_bal = bo_state['realized_pnl']
    smc_bal = smc_state['realized_pnl']
    rng_bal = rng_state['realized_pnl']
    pb_bal = pb_state['realized_pnl']

    bo_net = bo_bal - start_cap
    smc_net = smc_bal - start_cap
    rng_net = rng_bal - start_cap
    pb_net = pb_bal - start_cap

    max_bal = max(bo_bal, smc_bal, rng_bal, pb_bal)
    bo_crown = " 🏆 Leading" if (bo_bal == max_bal and bo_bal > start_cap) else ""
    smc_crown = " 🏆 Leading" if (smc_bal == max_bal and smc_bal > start_cap) else ""
    rng_crown = " 🏆 Leading" if (rng_bal == max_bal and rng_bal > start_cap) else ""
    pb_crown = " 🏆 Leading" if (pb_bal == max_bal and pb_bal > start_cap) else ""

    # بطاقة المقارنة المباشرة في الأعلى
    st.markdown("### 📊 Live 4-Way Scoreboard")
    col1, col2, col3, col4 = st.columns(4)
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
        s_col = "#00ff00" if smc_net >= 0 else "#ff4b4b"
        st.markdown(
            f"<div style='padding:14px; border-radius:10px; background-color:#1e2129; color:#ffffff; border-left: 5px solid #3498db;'>"
            f"<b style='font-size:15px;'>🎯 2. SMC Liquidity Sweep{smc_crown}</b><br>"
            f"<span style='font-size:26px; color:{s_col}; font-weight:bold;'>${smc_bal:.2f}</span> "
            f"<span style='color:{s_col}; font-size:14px;'>({smc_net:+.2f}$)</span><br>"
            f"<span style='color:#e2e8f0; font-size:12px;'>Active: <b>{smc_act}/{MAX_CONCURRENT_TRADES}</b> | Closed: <b>{smc_tot}</b> ({smc_win}W / {smc_loss}L) | WR: <b>{smc_wr:.0f}%</b></span>"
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

    with col4:
        p_col = "#00ff00" if pb_net >= 0 else "#ff4b4b"
        st.markdown(
            f"<div style='padding:14px; border-radius:10px; background-color:#1e2129; color:#ffffff; border-left: 5px solid #2ecc71;'>"
            f"<b style='font-size:15px;'>📈 4. Trend Pullback{pb_crown}</b><br>"
            f"<span style='font-size:26px; color:{p_col}; font-weight:bold;'>${pb_bal:.2f}</span> "
            f"<span style='color:{p_col}; font-size:14px;'>({pb_net:+.2f}$)</span><br>"
            f"<span style='color:#e2e8f0; font-size:12px;'>Active: <b>{pb_act}/{MAX_CONCURRENT_TRADES}</b> | Closed: <b>{pb_tot}</b> ({pb_win}W / {pb_loss}L) | WR: <b>{pb_wr:.0f}%</b></span>"
            f"</div>",
            unsafe_allow_html=True
        )

    st.markdown("---")
    tab1, tab2, tab3, tab4 = st.tabs([
        f"⚡ Volatility Breakout (${bo_bal:.2f})",
        f"🎯 SMC Liquidity Sweep (${smc_bal:.2f})",
        f"🔄 Range Reversion (${rng_bal:.2f})",
        f"📈 Trend Pullback (${pb_bal:.2f})"
    ])

    with tab1:
        render_arena_tab(bo_state, 'breakout', live_prices, bo_radar, trade_margin, trade_leverage)

    with tab2:
        render_arena_tab(smc_state, 'smc', live_prices, smc_radar, trade_margin, trade_leverage)

    with tab3:
        render_arena_tab(rng_state, 'range', live_prices, rng_radar, trade_margin, trade_leverage)

    with tab4:
        render_arena_tab(pb_state, 'pullback', live_prices, pb_radar, trade_margin, trade_leverage)

live_arena_dashboard()
