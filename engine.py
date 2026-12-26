import os
import json
import time
import shutil
import logging
import argparse
from logging.handlers import RotatingFileHandler

import requests

try:
    from dotenv import load_dotenv
    load_dotenv()
except Exception:
    pass

from core_logic import (
    ACTIVE_STRATEGIES,
    ALL_KNOWN_KEYS,
    SYMBOLS,
    build_exchange,
    fetch_live_prices_map,
    fetch_ohlcv_df_raw,
    get_btc_regime,
    get_default_data,
    is_legacy_5m_trade,
    normalize_data,
    now_cairo,
    now_utc,
    scan_strategy,
    update_strategy_trades,
)

# ==========================================
# إعدادات المحرك من متغيرات البيئة فقط
# ==========================================
JSONBIN_BIN_ID = os.getenv("JSONBIN_BIN_ID", "").strip()
JSONBIN_API_KEY = (os.getenv("JSONBIN_API_KEY") or os.getenv("JSONBIN_MASTER_KEY") or "").strip()
# استخدم "access" لو مرّرت X-Access-Key بصلاحية read+update، أو "master" لـ X-Master-Key
JSONBIN_AUTH_TYPE = os.getenv("JSONBIN_AUTH_TYPE", "master").strip().lower()

TRADE_MARGIN = float(os.getenv("TRADE_MARGIN", "5.0"))
TRADE_LEVERAGE = int(os.getenv("TRADE_LEVERAGE", "5"))
START_CAPITAL = float(os.getenv("START_CAPITAL", "20.0"))

POLL_INTERVAL_SEC = int(os.getenv("POLL_INTERVAL_SEC", "60"))
HEARTBEAT_INTERVAL_SEC = int(os.getenv("HEARTBEAT_INTERVAL_SEC", "1800"))  # كل 30 دقيقة لتوفير رصيد JSONBin

DATA_FILE = "trades_data_arena.json"
LOG_FILE = "paper_arena.log"
ARCHIVE_DIR = "logs_archive"


def setup_logger():
    lgr = logging.getLogger("sniper_paper_arena")
    if not lgr.handlers:
        lgr.setLevel(logging.INFO)
        fmt = logging.Formatter("%(asctime)s | %(levelname)s | %(message)s")
        fmt.converter = time.gmtime  # توقيت UTC للسجلات
        fh = RotatingFileHandler(LOG_FILE, maxBytes=2_000_000, backupCount=3, encoding="utf-8")
        fh.setFormatter(fmt)
        sh = logging.StreamHandler()
        sh.setFormatter(fmt)
        lgr.addHandler(fh)
        lgr.addHandler(sh)
    return lgr


logger = setup_logger()


def _jsonbin_headers(content_type=False, disable_versioning=False):
    headers = {}
    if JSONBIN_AUTH_TYPE == "access":
        headers["X-Access-Key"] = JSONBIN_API_KEY
    else:
        headers["X-Master-Key"] = JSONBIN_API_KEY
    if content_type:
        headers["Content-Type"] = "application/json"
    if disable_versioning:
        headers["X-Bin-Versioning"] = "false"
    return headers


def _atomic_write_json(path, data):
    tmp_path = f"{path}.tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp_path, path)


def load_state_from_cloud():
    """يرفع استثناءً عند فشل الشبكة حتى لا نكتب بيانات فارغة فوق الصفقات الحقيقية."""
    url = f"https://api.jsonbin.io/v3/b/{JSONBIN_BIN_ID}/latest"
    for attempt in range(3):
        try:
            res = requests.get(url, headers=_jsonbin_headers(), timeout=15)
            res.raise_for_status()
            raw_rec = res.json().get("record", {})
            if not any(k in raw_rec for k in ALL_KNOWN_KEYS):
                logger.info("JSONBin record empty — initializing fresh 8-strategy state.")
                return get_default_data(START_CAPITAL)
            return normalize_data(raw_rec, default_start_cap=START_CAPITAL)
        except Exception as e:
            wait = 2 ** (attempt + 1)
            logger.warning(f"Cloud GET retry {attempt+1} | err={e} | wait={wait}s")
            if attempt == 2:
                raise
            time.sleep(wait)


def save_state_to_cloud(data):
    url = f"https://api.jsonbin.io/v3/b/{JSONBIN_BIN_ID}"
    now_ts = time.time()
    data["last_updated"] = now_ts
    data["last_heartbeat"] = now_ts
    data["last_heartbeat_utc"] = now_utc().strftime("%Y-%m-%d %H:%M:%S UTC")
    data["last_heartbeat_cairo"] = now_cairo().strftime("%Y-%m-%d %I:%M:%S %p")

    payload_bytes = len(json.dumps(data, ensure_ascii=False).encode("utf-8"))
    if payload_bytes > 85_000:
        logger.warning(f"JSONBin payload approaching 100KB Free limit: {payload_bytes} bytes!")

    try:
        _atomic_write_json(DATA_FILE, data)
    except Exception as e:
        logger.warning(f"Local snapshot save warning: {e}")

    headers = _jsonbin_headers(content_type=True, disable_versioning=True)
    for attempt in range(3):
        try:
            res = requests.put(url, json=data, headers=headers, timeout=15)
            res.raise_for_status()
            logger.info(f"JSONBin PUT OK | bytes={payload_bytes} | utc={data['last_heartbeat_utc']}")
            return
        except Exception as e:
            wait = 2 ** (attempt + 1)
            logger.warning(f"Cloud PUT retry {attempt+1} | err={e} | wait={wait}s")
            if attempt == 2:
                raise
            time.sleep(wait)


def run_cycle(exchange, state):
    df_btc_1h = fetch_ohlcv_df_raw(exchange, "BTC/USDT:USDT", "1h", limit=100)
    btc_regime, btc_price = get_btc_regime(df_btc_1h)
    state["btc_regime"] = btc_regime
    state["btc_price"] = float(btc_price)

    needed_syms = set(SYMBOLS)
    for k in ACTIVE_STRATEGIES:
        needed_syms |= set(state[k]["active_trades"].keys())
    live_prices = fetch_live_prices_map(exchange, list(needed_syms))

    if not live_prices:
        logger.warning("Empty live_prices map — skipping cycle safely.")
        return state, False

    has_legacy_5m = any(
        is_legacy_5m_trade("scalp", tr)
        for tr in state["scalp"]["active_trades"].values()
    )
    dfs_cache = {}
    for sym in SYMBOLS:
        if has_legacy_5m:
            dfs_cache[(sym, "5m")] = fetch_ohlcv_df_raw(exchange, sym, "5m", limit=120)
        dfs_cache[(sym, "15m")] = fetch_ohlcv_df_raw(exchange, sym, "15m", limit=300)
        dfs_cache[(sym, "1h")] = fetch_ohlcv_df_raw(exchange, sym, "1h", limit=100)

    any_changed = False
    for k in ACTIVE_STRATEGIES:
        c_upd = update_strategy_trades(
            state[k], k, live_prices, dfs_cache, TRADE_MARGIN, TRADE_LEVERAGE, btc_regime=btc_regime
        )
        _, c_scn = scan_strategy(
            state[k], k, dfs_cache, live_prices, btc_regime,
            TRADE_MARGIN, TRADE_LEVERAGE, exchange=exchange, open_new_trades=True,
        )
        if c_upd or c_scn:
            any_changed = True

    return state, any_changed


def reset_arena():
    ts_tag = now_cairo().strftime("%Y-%m-%d_%H-%M-%S")
    os.makedirs(ARCHIVE_DIR, exist_ok=True)
    try:
        old_data = load_state_from_cloud()
        snap_path = os.path.join(ARCHIVE_DIR, f"trades_data_archive_{ts_tag}.json")
        _atomic_write_json(snap_path, old_data)
        logger.info(f"Archived old state to {snap_path}")
    except Exception as e:
        logger.warning(f"Could not archive old cloud state before reset: {e}")

    if os.path.exists(LOG_FILE) and os.path.getsize(LOG_FILE) > 0:
        shutil.copy2(LOG_FILE, os.path.join(ARCHIVE_DIR, f"paper_arena_{ts_tag}.log"))

    fresh = get_default_data(START_CAPITAL)
    save_state_to_cloud(fresh)
    logger.info(f"Reset complete — all 8 strategies set to ${START_CAPITAL:.2f}.")


def main():
    parser = argparse.ArgumentParser(description="OKX Futures 8-Strategy Paper Engine")
    parser.add_argument("--once", action="store_true", help="Run a single scan cycle (for cron/GitHub Actions)")
    parser.add_argument("--reset", action="store_true", help="Archive and reset all 8 strategies")
    args = parser.parse_args()

    if not JSONBIN_BIN_ID or not JSONBIN_API_KEY:
        raise RuntimeError("Missing JSONBIN_BIN_ID or JSONBIN_API_KEY in environment variables.")

    if args.reset:
        reset_arena()
        return

    exchange = build_exchange()
    state = load_state_from_cloud()
    last_save_ts = float(state.get("last_heartbeat") or state.get("last_updated") or 0.0)

    if args.once:
        state, changed = run_cycle(exchange, state)
        if changed or (time.time() - last_save_ts >= HEARTBEAT_INTERVAL_SEC):
            save_state_to_cloud(state)
        else:
            logger.info("No trade change and heartbeat fresh — skipping JSONBin PUT.")
        return

    logger.info(
        f"Continuous engine started | poll={POLL_INTERVAL_SEC}s | heartbeat={HEARTBEAT_INTERVAL_SEC}s | "
        f"margin=${TRADE_MARGIN} | lev={TRADE_LEVERAGE}x"
    )
    while True:
        try:
            state, changed = run_cycle(exchange, state)
            if changed or (time.time() - last_save_ts >= HEARTBEAT_INTERVAL_SEC):
                save_state_to_cloud(state)
                last_save_ts = time.time()
        except Exception as e:
            logger.exception(f"Engine cycle error (continuing): {e}")
        time.sleep(POLL_INTERVAL_SEC)


if __name__ == "__main__":
    main()
