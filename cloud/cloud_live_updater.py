"""JA_Portfolio_Suite v4.0 — Cloud Live & EOD Updater (GitHub Actions).
Updates docs/public_state.json for:
  - J&A 主基金 (Normalized Unit Model)
  - 個人組合 -C (Normalized Unit Model)
  - 個人組合 -Y (Normalized Unit Model)
Features:
  - Yahoo Finance v8 Chart JSON API (query1/query2 dual-node, zero cookie/crumb errors)
  - TWSE & TPEX OpenAPI fallback for Taiwan equities/ETFs
  - Manager FX Override precedence:
      1. docs/fx_overrides.json (manual cloud override)
      2. docs/public_state.json -> fx_overrides (Excel 10_管理者匯率覆寫 / Mega Bank official FX)
      3. Live Yahoo FX (TWD=X / HKDTWD=X) -> Bank of Taiwan CSV -> Open ER-API
  - Exact Taipei trading-day boundaries for Daily / MTD / YTD / Annual % returns
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import urllib.request
from bisect import bisect_right
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
TZ_TW = dt.timezone(dt.timedelta(hours=8))


def get_taipei_now() -> dt.datetime:
    return dt.datetime.now(TZ_TW)


def _http_get_json(url: str, timeout: int = 12) -> Optional[Any]:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception:
        return None


def _http_get_text(url: str, timeout: int = 12) -> Optional[str]:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read().decode("utf-8-sig", errors="replace")
    except Exception:
        return None


def fetch_yahoo_v8_quote(symbol: str) -> Optional[Dict[str, Any]]:
    """Fetch latest price via Yahoo Finance v8 Chart JSON API (query1 -> query2 dual-node)."""
    for host in ("query1.finance.yahoo.com", "query2.finance.yahoo.com"):
        url = f"https://{host}/v8/finance/chart/{symbol}?range=5d&interval=1d"
        data = _http_get_json(url)
        if not data:
            continue
        try:
            res = data["chart"]["result"][0]
            meta = res.get("meta", {})
            price = meta.get("regularMarketPrice")
            prev = meta.get("chartPreviousClose") or meta.get("previousClose")
            if price is None:
                closes = [c for c in (res.get("indicators", {}).get("quote", [{}])[0].get("close") or []) if c is not None]
                if closes:
                    price = closes[-1]
            if price is not None and float(price) > 0:
                return {
                    "price": float(price),
                    "prev_close": float(prev) if prev else None,
                    "source": "yahoo_v8",
                }
        except Exception:
            continue
    return None


def fetch_twse_tpex_close_map() -> Dict[str, float]:
    """Fetch TWSE + TPEX official daily close quotes as Taiwan fallback."""
    out: Dict[str, float] = {}
    twse = _http_get_json("https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL", timeout=15)
    if isinstance(twse, list):
        for row in twse:
            code = str(row.get("Code") or "").strip()
            cp = str(row.get("ClosingPrice") or "").replace(",", "").strip()
            if code and cp:
                try:
                    v = float(cp)
                    if v > 0:
                        out[f"{code}.TW"] = v
                except ValueError:
                    pass
    tpex = _http_get_json("https://www.tpex.org.tw/openapi/v1/tpex_mainboard_daily_close_quotes", timeout=15)
    if isinstance(tpex, list):
        for row in tpex:
            code = str(row.get("SecuritiesCompanyCode") or "").strip()
            cp = str(row.get("Close") or "").replace(",", "").strip()
            if code and cp:
                try:
                    v = float(cp)
                    if v > 0:
                        out[f"{code}.TWO"] = v
                except ValueError:
                    pass
    return out


def fetch_fx_live(ccy: str) -> Tuple[Optional[float], str]:
    """Fetch live FX to TWD via Yahoo v8 -> Bank of Taiwan CSV -> Open ER-API."""
    ccy = ccy.upper()
    if ccy == "TWD":
        return 1.0, "TWD"
    sym = "TWD=X" if ccy == "USD" else f"{ccy}TWD=X"
    q = fetch_yahoo_v8_quote(sym)
    if q and q["price"] > 0:
        return q["price"], "YahooFX"
    # Bank of Taiwan CSV fallback
    txt = _http_get_text("https://rate.bot.com.tw/xrt/flcsv/0/day")
    if txt:
        for line in txt.splitlines()[1:]:
            parts = line.split(",")
            if len(parts) > 13 and parts[0].strip().upper() == ccy:
                try:
                    buy = float(parts[3])
                    sell = float(parts[13])
                    if buy > 0 and sell > 0:
                        return round((buy + sell) / 2.0, 4), "BOT_FX"
                except ValueError:
                    pass
    # Open ER-API fallback
    er = _http_get_json(f"https://open.er-api.com/v6/latest/{ccy}")
    if isinstance(er, dict) and er.get("rates", {}).get("TWD"):
        return float(er["rates"]["TWD"]), "OpenER_FX"
    return None, "fallback_last"


def resolve_fx_rate(
    ccy: str,
    today_str: str,
    cloud_overrides: Dict[str, Any],
    state_overrides: Dict[str, Any],
    live_fx_cache: Dict[str, Tuple[Optional[float], str]],
    fallback_fx: float,
) -> Tuple[float, str]:
    """Resolve FX with strict Manager Override precedence:
    1. docs/fx_overrides.json (manual cloud override)
    2. public_state.json -> fx_overrides (Excel 10_管理者匯率覆寫 / Mega Bank official FX)
    3. Live Yahoo FX / BOT / Open ER-API
    4. Last known FX from public_state
    """
    ccy = ccy.upper()
    if ccy == "TWD":
        return 1.0, "TWD"

    # Priority 1: Cloud manual override file
    if today_str in cloud_overrides and isinstance(cloud_overrides[today_str], dict):
        v = cloud_overrides[today_str].get(ccy)
        if v and float(v) > 0:
            return float(v), "AdminCloudOverride"

    # Priority 2: State overrides (Excel 10_管理者匯率覆寫 / Mega Bank official FX)
    if today_str in state_overrides and isinstance(state_overrides[today_str], dict):
        v = state_overrides[today_str].get(ccy)
        if v and float(v) > 0:
            src = state_overrides[today_str].get("source", "AdminOverride")
            return float(v), str(src)

    # Priority 3: Live FX
    if ccy not in live_fx_cache:
        live_fx_cache[ccy] = fetch_fx_live(ccy)
    rate, src = live_fx_cache[ccy]
    if rate and rate > 0:
        return rate, src

    return float(fallback_fx or 32.0), "last_cached"


def _compute_period_returns_from_series(dates: List[str], navs: List[float], live_nav: float, today_str: str) -> Dict[str, Any]:
    """Compute exact Daily, MTD, YTD % returns anchored to Taipei today_str."""
    if not dates or not navs:
        return {}
    today_dt = dt.date.fromisoformat(today_str)

    # Previous trading day base: last date strictly < today_str (or last available if today_str <= dates[-1])
    prev_day_idx = bisect_right(dates, (today_dt - dt.timedelta(days=1)).isoformat()) - 1
    if prev_day_idx < 0:
        prev_day_idx = max(0, len(dates) - 2)

    prev_month_end = (today_dt.replace(day=1) - dt.timedelta(days=1)).isoformat()
    mtd_idx = bisect_right(dates, prev_month_end) - 1
    if mtd_idx < 0:
        mtd_idx = 0

    prev_year_end = f"{today_dt.year - 1}-12-31"
    ytd_idx = bisect_right(dates, prev_year_end) - 1
    if ytd_idx < 0:
        ytd_idx = 0

    def _ret(idx: int) -> Dict[str, Any]:
        b_nav = float(navs[idx])
        r = (live_nav / b_nav - 1.0) if b_nav > 0 else 0.0
        return {"base_date": dates[idx], "base_nav": round(b_nav, 4), "return_pct": round(r, 6)}

    return {
        "as_of_date": today_str,
        "daily": _ret(prev_day_idx),
        "mtd": _ret(mtd_idx),
        "ytd": _ret(ytd_idx),
    }


def _update_normalized_portfolio(
    unit_holdings: List[Dict[str, Any]],
    unit_cash: List[Dict[str, Any]],
    quote_cache: Dict[str, Optional[Dict[str, Any]]],
    tw_fallback: Dict[str, float],
    today_str: str,
    cloud_overrides: Dict[str, Any],
    state_overrides: Dict[str, Any],
    live_fx_cache: Dict[str, Tuple[Optional[float], str]],
) -> Tuple[float, Dict[str, Any]]:
    """Revalue normalized units using live quotes + manager FX overrides."""
    total_norm_nav = 0.0
    usd_fx_used, usd_fx_src = resolve_fx_rate("USD", today_str, cloud_overrides, state_overrides, live_fx_cache, 32.0)
    quoted_ok = 0
    total_h = len(unit_holdings)

    for h in unit_holdings:
        ys = h.get("yahoo_symbol") or h.get("symbol")
        ccy = str(h.get("currency") or "TWD").upper()
        if ys not in quote_cache:
            quote_cache[ys] = fetch_yahoo_v8_quote(ys)
        q = quote_cache[ys]
        if q and q["price"] > 0:
            px = q["price"]
            quoted_ok += 1
        elif ys in tw_fallback:
            px = tw_fallback[ys]
            quoted_ok += 1
        else:
            px = float(h.get("last_price") or 0.0)

        fx_rate, _ = resolve_fx_rate(ccy, today_str, cloud_overrides, state_overrides, live_fx_cache, float(h.get("last_fx") or 1.0))
        h["live_price"] = round(px, 4)
        h["live_fx"] = round(fx_rate, 4)
        total_norm_nav += float(h.get("norm_units") or 0.0) * px * fx_rate

    for c in unit_cash:
        ccy = str(c.get("currency") or "TWD").upper()
        fx_rate, _ = resolve_fx_rate(ccy, today_str, cloud_overrides, state_overrides, live_fx_cache, float(c.get("last_fx") or 1.0))
        c["live_fx"] = round(fx_rate, 4)
        total_norm_nav += float(c.get("norm_units") or 0.0) * fx_rate

    # Recompute normalized weights
    if total_norm_nav > 0:
        for h in unit_holdings:
            h["live_weight"] = round((float(h.get("norm_units") or 0.0) * h["live_price"] * h["live_fx"]) / total_norm_nav, 6)
        for c in unit_cash:
            c["live_weight"] = round((float(c.get("norm_units") or 0.0) * c["live_fx"]) / total_norm_nav, 6)

    info = {
        "quoted_ok": quoted_ok,
        "total_holdings": total_h,
        "usd_fx": round(usd_fx_used, 4),
        "usd_fx_source": usd_fx_src,
    }
    return total_norm_nav, info


def update_public_state_file(state_path: Path, fx_override_path: Optional[Path] = None, force: bool = False) -> Dict[str, Any]:
    now_tw = get_taipei_now()
    today_str = now_tw.date().isoformat()
    if not force and now_tw.weekday() >= 5:
        print(f"[SKIP] 台北時間 {today_str} 為週末，略過盤中更新（可用 --force 強制執行）。")
        return {"skipped": True, "reason": "weekend"}

    state = json.loads(state_path.read_text(encoding="utf-8"))
    cloud_overrides: Dict[str, Any] = {}
    if fx_override_path and fx_override_path.is_file():
        try:
            cloud_overrides = json.loads(fx_override_path.read_text(encoding="utf-8-sig"))
        except Exception:
            cloud_overrides = {}

    state_overrides = state.get("fx_overrides") or {}
    quote_cache: Dict[str, Optional[Dict[str, Any]]] = {}
    live_fx_cache: Dict[str, Tuple[Optional[float], str]] = {}
    tw_fallback = fetch_twse_tpex_close_map()

    updated_summary: Dict[str, Any] = {"updated_at": now_tw.strftime("%Y-%m-%d %H:%M:%S CST")}

    # 1. Update J&A Main Fund
    ja = state.get("ja")
    if ja and ja.get("unit_holdings"):
        live_nav, qinfo = _update_normalized_portfolio(
            ja["unit_holdings"],
            ja.get("unit_cash") or [],
            quote_cache,
            tw_fallback,
            today_str,
            cloud_overrides,
            state_overrides,
            live_fx_cache,
        )
        if live_nav > 0:
            nav_to_idx = float((ja.get("meta") or {}).get("nav_to_idx") or 1.0)
            live_idx = live_nav * nav_to_idx
            dates = (ja.get("series") or {}).get("dates") or []
            ja_idx_series = (ja.get("series") or {}).get("ja") or []
            pp = _compute_period_returns_from_series(dates, ja_idx_series, live_idx, today_str)
            ja["live_quote"] = {
                "as_of_date": today_str,
                "updated_at": now_tw.strftime("%Y-%m-%d %H:%M:%S CST"),
                "live_nav": round(live_nav, 4),
                "live_index": round(live_idx, 4),
                "usd_fx": qinfo["usd_fx"],
                "usd_fx_source": qinfo["usd_fx_source"],
                "quoted_ok": qinfo["quoted_ok"],
                "total_holdings": qinfo["total_holdings"],
                "period_pnl": pp,
            }
            updated_summary["ja"] = {"live_nav": round(live_nav, 4), "usd_fx": qinfo["usd_fx"], "fx_src": qinfo["usd_fx_source"]}

    # 2. Update Personal Portfolios (-C, -Y)
    personal = state.get("personal") or {}
    for slot_id in ("personal_chun", "personal_yue"):
        p_obj = personal.get(slot_id)
        if not p_obj or not p_obj.get("unit_holdings"):
            continue
        live_idx, qinfo = _update_normalized_portfolio(
            p_obj["unit_holdings"],
            p_obj.get("unit_cash") or [],
            quote_cache,
            tw_fallback,
            today_str,
            cloud_overrides,
            state_overrides,
            live_fx_cache,
        )
        if live_idx > 0:
            hist = p_obj.get("history")
            if isinstance(hist, list) and hist:
                dates = [r["date"] for r in hist if "date" in r]
                navs = [float(r["nav"]) for r in hist if "nav" in r]
            elif isinstance(hist, dict):
                dates = hist.get("dates") or []
                navs = hist.get("nav") or []
            else:
                ser = (p_obj.get("analytics") or {}).get("series") or {}
                dates = ser.get("dates") or []
                navs = ser.get("nav") or []
            pp = _compute_period_returns_from_series(dates, navs, live_idx, today_str)
            p_obj["live_quote"] = {
                "as_of_date": today_str,
                "updated_at": now_tw.strftime("%Y-%m-%d %H:%M:%S CST"),
                "live_nav": round(live_idx, 4),
                "usd_fx": qinfo["usd_fx"],
                "usd_fx_source": qinfo["usd_fx_source"],
                "quoted_ok": qinfo["quoted_ok"],
                "total_holdings": qinfo["total_holdings"],
                "period_pnl": pp,
            }
            updated_summary[slot_id] = {"live_nav": round(live_idx, 4), "usd_fx": qinfo["usd_fx"], "fx_src": qinfo["usd_fx_source"]}

    state["cloud_last_updated"] = now_tw.strftime("%Y-%m-%d %H:%M:%S CST")
    state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    print("[OK] 雲端去識別化公開報價更新完成：", json.dumps(updated_summary, ensure_ascii=False))
    return updated_summary


def main() -> None:
    parser = argparse.ArgumentParser(description="JA_Portfolio_Suite v4.0 Cloud Live Updater")
    parser.add_argument("--state", default="docs/public_state.json", help="Path to public_state.json")
    parser.add_argument("--fx-override", default="docs/fx_overrides.json", help="Optional manager FX override JSON")
    parser.add_argument("--force", action="store_true", help="Run even on weekends")
    args = parser.parse_args()
    state_path = Path(args.state)
    if not state_path.is_file():
        print(f"[SKIP] 找不到 {state_path}")
        sys.exit(0)
    update_public_state_file(state_path, Path(args.fx_override), force=args.force)


if __name__ == "__main__":
    main()
