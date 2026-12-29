import os
import time
import logging

import requests
import streamlit as st

from core_logic import (
    ACTIVE_STRATEGIES,
    ALL_KNOWN_KEYS,
    MAX_CONCURRENT_TRADES,
    OKX_ROUND_TRIP_FEE,
    SYMBOLS,
    build_daily_performance_df,
    build_exchange,
    build_overlap_info,
    build_side_breakdown_df,
    build_strategy_readiness_df,
    build_symbol_breakdown_df,
    calc_stats,
    fetch_live_prices_map,
    fetch_ohlcv_df_raw,
    format_duration,
    get_btc_regime,
    get_default_data,
    get_earliest_trade_date,
    get_today_utc_summary,
    get_trade_time_rule,
    is_legacy_5m_trade,
    normalize_data,
    now_cairo,
    now_utc,
    scan_strategy,
)

logger = logging.getLogger("sniper_paper_arena_ui")

st.set_page_config(page_title="8-Strategy Crypto Arena v2.1 (OKX Futures)", layout="wide")
st.title("⚔️ Sniper Bot — 8-Strategy Smart Paper Arena v2.1 (Read-Only Dashboard)")


def _get_secret(key_name, default=""):
    val = os.getenv(key_name)
    if val:
        return val
    try:
        return st.secrets.get(key_name, default)
    except Exception:
        return default


# يوضعان في Streamlit Secrets فقط — بدون أي مفاتيح مكتوبة داخل الكود
JSONBIN_BIN_ID = str(_get_secret("JSONBIN_BIN_ID", "")).strip()
JSONBIN_READ_KEY = str(_get_secret("JSONBIN_READ_KEY", "")).strip()  # X-Access-Key (Read Only)
JSONBIN_MASTER_FALLBACK = str(_get_secret("JSONBIN_API_KEY", "") or _get_secret("JSONBIN_MASTER_KEY", "")).strip()
JSONBIN_AUTH_TYPE = str(_get_secret("JSONBIN_AUTH_TYPE", "master")).strip().lower()


def _read_headers():
    # لا نرسل الهيدرين معاً حتى لا يطغى X-Master-Key على X-Access-Key
    if JSONBIN_READ_KEY:
        return {"X-Access-Key": JSONBIN_READ_KEY}
    if JSONBIN_AUTH_TYPE == "access":
        return {"X-Access-Key": JSONBIN_MASTER_FALLBACK}
    return {"X-Master-Key": JSONBIN_MASTER_FALLBACK}


def _write_headers():
    headers = {"Content-Type": "application/json", "X-Bin-Versioning": "false"}
    if JSONBIN_AUTH_TYPE == "access":
        headers["X-Access-Key"] = JSONBIN_MASTER_FALLBACK
    else:
        headers["X-Master-Key"] = JSONBIN_MASTER_FALLBACK
    return headers


@st.cache_data(ttl=60, show_spinner=False)
def read_cloud_state(default_start_cap=20.0):
    if not JSONBIN_BIN_ID or not (JSONBIN_READ_KEY or JSONBIN_MASTER_FALLBACK):
        return None, "Missing JSONBIN_BIN_ID or JSONBIN_READ_KEY in Streamlit Secrets."
    try:
        url = f"https://api.jsonbin.io/v3/b/{JSONBIN_BIN_ID}/latest"
        res = requests.get(url, headers=_read_headers(), timeout=15)
        if res.status_code != 200:
            return None, f"HTTP {res.status_code}"
        raw_rec = res.json().get("record", {})
        if not any(k in raw_rec for k in ALL_KNOWN_KEYS):
            return get_default_data(default_start_cap), None
        return normalize_data(raw_rec, default_start_cap=default_start_cap), None
    except Exception as e:
        return None, str(e)


@st.cache_resource
def get_public_exchange():
    return build_exchange()


@st.cache_data(ttl=45, show_spinner=False)
def fetch_ohlcv_cached(symbol, timeframe, limit=300):
    ex = get_public_exchange()
    return fetch_ohlcv_df_raw(ex, symbol, timeframe, limit=limit)


def render_arena_tab(state, strat_key, live_prices, radar_rows, default_margin, default_lev, per_trade_shared):
    today_info = get_today_utc_summary(state)
    st.caption(f"📊 Today (UTC): **{today_info['today_net']:+.2f}$** ({today_info['today_count']} trades)")

    st.markdown(f"### 🟢 Active Trades (Max {MAX_CONCURRENT_TRADES} Concurrent — Managed by Engine)")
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
        tp1_split = float(
            trade.get(
                'tp1_split',
                0.75 if strat_key == 'scalp'
                else (0.70 if strat_key in ('range', 'supertrend')
                else (0.60 if strat_key == 'session' else 0.50)),
            )
        )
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
            - **Mode:** {trade.get('mode', strat_key)}
            - **Side:** {side_badge} | **Margin:** ${margin:.2f} × **{lev}x** = **${pos_size:.2f}**
            - **Entry:** ${entry:.4f} | **Live:** ${live_price:.4f}
            - **Net PnL (After {fee_pct_disp} Fee):** <span style='color:{pnl_color}'><b>${est_net_usd:+.2f} ({est_roi_pct:+.1f}% ROI)</b></span>
            - **🕒 Opened (Cairo):** {trade.get('open_time', 'N/A')} | **⏳ Duration:** {duration_str}{time_limit_txt}
            - **🎯 TP1 ({split_pct_label}% + BE | +{tp1_pct_disp:.2f}%):** ${tp1:.4f} {'✅ Hit' if tp1_done else ''}
            - **🚀 TP2 (Full Target | +{tp2_pct_disp:.2f}%):** ${tp2:.4f}
            - <span style='color:#ff4b4b'>**🛑 Stop Loss:** ${sl:.4f}</span>
            """, unsafe_allow_html=True)

    st.markdown("---")
    st.markdown("### 📁 Closed Trades History")
    if not state['closed_trades']:
        st.info("No closed trades in archive yet.")
    else:
        for ct in reversed(list(state['closed_trades'])):
            net_usd = ct.get('net_pnl_usd', 0.0)
            c_color = "#00ff00" if net_usd >= 0 else "#ff4b4b"
            with st.expander(f"Closed: {ct['symbol']} | {ct['side']} | Net: ${net_usd:+.2f} ({ct['final_pnl']:+.1f}%)"):
                st.markdown(f"""
                - **Mode:** {ct['mode']}
                - **Entry:** ${ct['entry']:.4f} → **Close:** ${ct['close_price']:.4f}
                - **Net PnL:** <span style='color:{c_color}'><b>${net_usd:+.2f} ({ct['final_pnl']:+.1f}% ROI)</b></span>
                - **📥 Opened:** {ct['open_time']} | **📤 Closed:** {ct['close_time']} ({ct['duration']})
                """, unsafe_allow_html=True)

    st.markdown("---")
    st.markdown("### 📡 Strategy Radar (Live View)")
    st.dataframe(radar_rows, use_container_width=True, hide_index=True)


# ==========================================
# الشريط الجانبي (للعرض والتصفية فقط)
# ==========================================
st.sidebar.markdown("### 🧪 Paper Arena Viewer (v2.1)")
st.sidebar.info("🔒 هذه الواجهة **للعرض فقط** ولا تكتب على JSONBin لتجنب تضارب البيانات مع `engine.py` (ما عدا زر الـ Reset أدناه).")

if st.sidebar.button("🔄 Refresh Cloud Data Now"):
    read_cloud_state.clear()
    fetch_ohlcv_cached.clear()
    st.rerun()

st.sidebar.caption(f"📏 Fee: {OKX_ROUND_TRIP_FEE * 100:.2f}% Round-Trip | TP1 (50-75%) + BE (+0.35%)")
st.sidebar.caption("🚀 Scalp v2.1: 15m (SL -0.55%..-0.70% | TP1 +0.60%..+0.90% | TP2 +1.10%..+1.60% | Split 75%)")
st.sidebar.caption("🛡️ Range/Extreme: ADX <= 20.5 + Vol & 1H EMA Guards")
st.sidebar.caption("🕒 Session Momentum: 07–20 UTC (ADX >= 21.0 + Vol 1.45x + 1H EMA | Split 60%)")

trade_margin = st.sidebar.number_input("Display Margin / Trade ($):", min_value=1.0, value=5.0, step=0.5)
trade_leverage = st.sidebar.slider("Display Leverage (x):", min_value=1, max_value=20, value=5)
start_cap = st.sidebar.number_input("Starting Capital / Strategy ($):", min_value=5.0, value=20.0, step=1.0)

bot_data, load_err = read_cloud_state(default_start_cap=start_cap)
if load_err:
    st.error(f"⚠️ تعذّر قراءة حالة البوت من JSONBin: {load_err}")
    st.stop()

st.sidebar.markdown("---")
st.sidebar.markdown("### 📅 فلتر تقييم المقارنة")
default_eval_start = get_earliest_trade_date(bot_data)
use_date_filter = st.sidebar.checkbox("تفعيل فلتر تاريخ البداية (فصل القديم)", value=False)
eval_start_date = st.sidebar.date_input("تاريخ بداية التقييم:", value=default_eval_start, disabled=not use_date_filter)
target_sample_size = st.sidebar.number_input("عدد الصفقات المطلوب للحكم:", min_value=5, max_value=100, value=50, step=5)
active_filter_date = eval_start_date if use_date_filter else None

# ==========================================
# قسم إعادة التصفير (Reset Arena)
# ==========================================
st.sidebar.markdown("---")
st.sidebar.markdown("### ⚙️ إدارة الحساب (Reset)")
confirm_reset = st.sidebar.checkbox(f"أكيد عايزة أصفر كل الاستراتيجيات الـ 8 لـ ${start_cap:.2f}")

if st.sidebar.button("🗑️ Reset Arena Now", type="primary", disabled=not confirm_reset):
    if not JSONBIN_BIN_ID or not JSONBIN_MASTER_FALLBACK:
        st.sidebar.error("❌ مش لاقي `JSONBIN_API_KEY` (مفتاح الكتابة) في Streamlit Secrets!")
    else:
        try:
            fresh_data = get_default_data(start_cap)
            url = f"https://api.jsonbin.io/v3/b/{JSONBIN_BIN_ID}"
            res = requests.put(url, json=fresh_data, headers=_write_headers(), timeout=15)
            res.raise_for_status()
            read_cloud_state.clear()
            fetch_ohlcv_cached.clear()
            st.sidebar.success(f"✅ تم التصفير بنجاح! كل الاستراتيجيات رجعت ${start_cap:.2f}.")
            st.rerun()
        except Exception as e:
            st.sidebar.error(f"❌ فشل التصفير: {e}")


@st.fragment(run_every=30)
def live_arena_viewer():
    current_data, err = read_cloud_state(default_start_cap=start_cap)
    if err or current_data is None:
        st.error(f"⚠️ خطأ أثناء تحديث القراءة من JSONBin: {err}")
        return

    states = {k: current_data[k] for k in ACTIVE_STRATEGIES}

    # مراقبة نبض المحرك (Heartbeat كل 30 دقيقة)
    last_hb = float(current_data.get("last_heartbeat") or current_data.get("last_updated") or 0.0)
    age_sec = max(0.0, time.time() - last_hb) if last_hb > 0 else None
    age_min = (age_sec / 60.0) if age_sec is not None else None

    if age_min is None:
        st.warning("⚠️ لم يُسجّل أي نبض من `engine.py` بعد.")
    elif age_min > 35:
        st.error(f"⚠️ تحذير توقف المحرك: آخر تحديث من `engine.py` كان منذ **{format_duration(age_sec)}** ({current_data.get('last_heartbeat_cairo') or '—'}).")
    else:
        st.success(f"✅ المحرك يعمل بانتظام — آخر حفظ/Heartbeat منذ **{age_min:.1f} دقيقة** (Cairo: {current_data.get('last_heartbeat_cairo') or '—'}).")

    st.caption(f"🕒 Cairo: {now_cairo().strftime('%I:%M:%S %p')} | UTC: {now_utc().strftime('%H:%M')} | Viewer Auto-Refresh: 30s")

    # سحب الأسعار العامة للعرض والرادار فقط (بدون تنفيذ صفقات)
    live_prices = {}
    dfs_cache = {}
    btc_regime = current_data.get("btc_regime", "NEUTRAL")
    btc_price = float(current_data.get("btc_price", 0.0) or 0.0)

    try:
        ex = get_public_exchange()
        df_btc_1h = fetch_ohlcv_cached("BTC/USDT:USDT", "1h", limit=100)
        btc_regime, btc_price = get_btc_regime(df_btc_1h)
        needed_syms = set(SYMBOLS)
        for k in ACTIVE_STRATEGIES:
            needed_syms |= set(states[k]["active_trades"].keys())
        live_prices = fetch_live_prices_map(ex, list(needed_syms))
        for sym in SYMBOLS:
            dfs_cache[(sym, "15m")] = fetch_ohlcv_cached(sym, "15m", limit=300)
            dfs_cache[(sym, "1h")] = fetch_ohlcv_cached(sym, "1h", limit=100)
    except Exception as e:
        st.warning(f"⚠️ عرض الأسعار الحية والرادار متعثر مؤقتاً ({e}) — أرقام الصفقات المحفوظة أدناه سليمة.")

    btc_badge = "🟢 BULLISH" if btc_regime == "BULLISH" else ("🔴 BEARISH" if btc_regime == "BEARISH" else "🟡 NEUTRAL")
    st.info(
        f"🛡️ **BTC Futures Guard (1H):** BTC is **{btc_badge}** (${btc_price:,.1f}) "
        f"— 8 Paper Strategies v2.1 | Fee: **{OKX_ROUND_TRIP_FEE * 100:.2f}%** | TP1: **50-75%**."
    )

    radars = {}
    for k in ACTIVE_STRATEGIES:
        rad_rows, _ = scan_strategy(
            states[k], k, dfs_cache, live_prices, btc_regime,
            trade_margin, trade_leverage, exchange=None, open_new_trades=False,
        )
        radars[k] = rad_rows

    today_summaries = {k: get_today_utc_summary(states[k]) for k in ACTIVE_STRATEGIES}
    overlap_notes, per_trade_shared, overlap_rows = build_overlap_info(current_data)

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

    st.markdown("### 📊 Live Paper Scoreboard (8 Strategies Comparison — v2.1)")
    for row_items in (card_meta[:4], card_meta[4:]):
        cols = st.columns(4)
        for col_obj, (k, title_base, border_c) in zip(cols, row_items):
            tot_v, win_v, loss_v, wr_v, act_v = calc_stats(states[k])
            bal_v = bals[k]
            net_v = bal_v - start_cap
            t_info = today_summaries[k]
            crown = " 🏆" if (bal_v == max_bal and bal_v > start_cap) else ""
            v_col = "#00ff00" if net_v >= 0 else "#ff4b4b"
            day_col = "#00ff00" if t_info['today_net'] >= 0 else "#ff9f43"
            with col_obj:
                st.markdown(
                    f"<div style='padding:12px; border-radius:10px; background-color:#1e2129; color:#ffffff; border-left: 5px solid {border_c}; margin-bottom:8px;'>"
                    f"<b style='font-size:13px;'>{title_base}{crown}</b><br>"
                    f"<span style='font-size:22px; color:{v_col}; font-weight:bold;'>${bal_v:.2f}</span> "
                    f"<span style='color:{v_col}; font-size:12px;'>({net_v:+.2f}$)</span><br>"
                    f"<span style='color:#e2e8f0; font-size:11px;'>Act: <b>{act_v}/{MAX_CONCURRENT_TRADES}</b> | Cls: <b>{tot_v}</b> ({win_v}W/{loss_v}L) | WR: <b>{wr_v:.0f}%</b></span><br>"
                    f"<span style='color:{day_col}; font-size:10px;'>Today (UTC): <b>{t_info['today_net']:+.2f}$</b> ({t_info['today_count']} trades)</span>"
                    f"</div>",
                    unsafe_allow_html=True
                )

    if overlap_rows:
        st.warning(f"⚠️ **تنبيه تداخل العملات المفتوحة ({len(overlap_rows)} عملة مشتركة — للمراقبة فقط بدون منع الدخول):**")
        st.dataframe(overlap_rows, use_container_width=True, hide_index=True)

    filter_badge = f" (من تاريخ {active_filter_date})" if active_filter_date else " (كل التاريخ)"

    st.markdown("---")
    st.markdown(f"### 🏆 Strategy Comparison & Winner Verdict{filter_badge}")
    st.dataframe(
        build_strategy_readiness_df(
            current_data,
            start_date=active_filter_date,
            target_sample=target_sample_size,
            overlap_notes=overlap_notes,
            start_cap=start_cap,
            trade_margin=trade_margin,
        ),
        use_container_width=True,
        hide_index=True,
    )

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
            render_arena_tab(states[k], k, live_prices, radars[k], trade_margin, trade_leverage, per_trade_shared)

    st.markdown("---")
    col_dir, col_sym = st.columns(2)
    with col_dir:
        st.markdown(f"### ↕️ LONG vs SHORT Breakdown{filter_badge}")
        st.dataframe(build_side_breakdown_df(current_data, start_date=active_filter_date), use_container_width=True, hide_index=True)
    with col_sym:
        st.markdown(f"### 🪙 Performance by Coin{filter_badge}")
        st.dataframe(build_symbol_breakdown_df(current_data, start_date=active_filter_date), use_container_width=True, hide_index=True)

    st.markdown("---")
    st.markdown(f"### 📅 Daily Performance Tracker{filter_badge}")
    st.dataframe(build_daily_performance_df(current_data, start_date=active_filter_date), use_container_width=True, hide_index=True)


live_arena_viewer()
