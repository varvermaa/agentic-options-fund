"""Backtests weekly credit spreads on historical option prices against T-bills, after tax.

  python3 research/backtest.py SPY QQQ IWM
"""
import datetime as dt
import itertools
import json
import math
import os
import statistics as st
import sys
from collections.abc import Callable
from typing import Any, cast

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
from antpaper import alpaca
from antpaper import pricing as px

CACHE = os.path.join(HERE, "research", "cache")
RF = 0.0435
START = dt.date(2024, 2, 9)
END = dt.date(2026, 12, 11)
SHIFT_EXPIRY_BACK_ON_HOLIDAY = dt.timedelta(days=1)
NO_QUOTE_TODAY = KeyError
TAX_ETF_SHORT_TERM = 0.32
TAX_1256_BLEND = 0.6 * 0.15 + 0.4 * 0.32


def cached(name: str, fn: Callable[[], Any]) -> Any:
    p = os.path.join(CACHE, name)
    if os.path.exists(p):
        return json.load(open(p))
    v = fn()
    os.makedirs(CACHE, exist_ok=True)
    json.dump(v, open(p, "w"))
    return v


def closes(sym: str) -> dict[str, float]:
    def get() -> dict[str, float]:
        bars = alpaca._paged(f"{alpaca.DATA}/v2/stocks/{sym}/bars",
                             {"timeframe": "1Day", "start": "2023-12-01", "end": END.isoformat(), "limit": 10000,
                              "adjustment": "raw", "feed": "sip"}, "bars")
        return {b["t"][:10]: b["c"] for b in bars}
    return cached(f"{sym}_closes.json", get)


def occ(sym: str, exp: dt.date, right: str, k: float) -> str:
    return f"{sym}{exp.strftime('%y%m%d')}{right}{int(round(k * 1000)):08d}"


def option_bars(sym: str, entry: dt.date, exp: dt.date, spot: float, step: float) -> dict[str, Any]:
    """Daily closes for strikes within +-12% of spot, both rights, entry..expiry."""
    def get() -> dict[str, Any]:
        lo, hi = math.floor(spot * 0.88 / step) * step, math.ceil(spot * 1.12 / step) * step
        ks = [round(lo + i * step, 2) for i in range(int(round((hi - lo) / step)) + 1)]
        syms = [occ(sym, exp, r, k) for r in "PC" for k in ks]
        out = {}
        for i in range(0, len(syms), 100):
            part = alpaca._paged(f"{alpaca.DATA}/v1beta1/options/bars",
                                 {"symbols": ",".join(syms[i:i + 100]), "timeframe": "1Day",
                                  "start": entry.isoformat(), "end": exp.isoformat(), "limit": 10000}, "bars")
            out.update({s: {b["t"][:10]: b["c"] for b in v} for s, v in part.items()})
        return out
    return cached(f"{sym}_{exp.isoformat()}.json", get)


def bs_iv(price: float, S: float, K: float, T: float, right: str) -> float | None:
    try:
        return px.implied_vol(price, S, K, T, RF, right)
    except Exception:
        return None


def realized(cl: dict[str, float], day: str, n: int = 10) -> float | None:
    days = sorted(d for d in cl if d <= day)[-(n + 1):]
    if len(days) < n + 1:
        return None
    r = [math.log(cl[days[i + 1]] / cl[days[i]]) for i in range(n)]
    return st.pstdev(r) * math.sqrt(252)


def build_trades(sym: str, step: float) -> tuple[dict[str, float], list[str], list[dict[str, Any]]]:
    cl = closes(sym)
    days = sorted(cl)
    trades_raw: list[dict[str, Any]] = []
    d = START
    while d <= END:
        if d.weekday() == 4:
            entry = d.isoformat()
            if entry in cl:
                exp = d + dt.timedelta(days=7)
                while exp.isoformat() not in cl and exp > d + dt.timedelta(days=4):
                    exp -= SHIFT_EXPIRY_BACK_ON_HOLIDAY
                if exp.isoformat() in cl:
                    bars = option_bars(sym, d, exp, cl[entry], step)
                    if bars:
                        trades_raw.append({"entry": entry, "exp": exp.isoformat(), "bars": bars})
        d += dt.timedelta(days=1)
    return cl, days, trades_raw


def pick(bars: dict[str, Any], sym: str, entry: str, exp: str, S: float, right: str, delta: float, width_frac: float, step: float, T: float) -> dict[str, Any] | None:
    best: tuple[float, float, float] | None = None
    for s, b in bars.items():
        if s[len(sym) + 6] != right or entry not in b:
            continue
        k = int(s[-8:]) / 1000
        if (right == "P" and k >= S) or (right == "C" and k <= S):
            continue
        iv = bs_iv(b[entry], S, k, T, right)
        if not iv:
            continue
        dl = abs(px.bs_delta(S, k, T, RF, iv, right))
        if best is None or abs(dl - delta) < abs(best[1] - delta):
            best = (k, dl, iv)
    if not best:
        return None
    k = best[0]
    w = max(step, round(width_frac * S / step) * step)
    kl = round(k - w, 2) if right == "P" else round(k + w, 2)
    ss, sl = occ(sym, dt.date.fromisoformat(exp), right, k), occ(sym, dt.date.fromisoformat(exp), right, kl)
    if ss not in bars or sl not in bars or entry not in bars[sl]:
        return None
    return {"short": ss, "long": sl, "k": k, "kl": kl, "w": w, "right": right}


def simulate(sym: str, cl: dict[str, float], raw: list[dict[str, Any]], step: float, structure: str, delta: float,
             width_frac: float, slip: float, fee: float, tp: float = 0.5, stop: float = 2.0, filt: str | None = None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for t in raw:
        entry, exp, bars = t["entry"], t["exp"], t["bars"]
        S = cl[entry]
        T = (dt.date.fromisoformat(exp) - dt.date.fromisoformat(entry)).days / 365
        if filt:
            atm = min((s for s in bars if s[len(sym) + 6] == "P" and entry in bars[s]),
                      key=lambda s: abs(int(s[-8:]) / 1000 - S), default=None)
            iv = bs_iv(bars[atm][entry], S, int(atm[-8:]) / 1000, T, "P") if atm else None
            rv = realized(cl, entry)
            ma = st.mean([cl[x] for x in sorted(d for d in cl if d <= entry)[-20:]])
            if "vrp" in filt and (not iv or not rv or iv / rv < 1.1):
                continue
            if "trend" in filt and S < ma:
                continue
        rights = {"put": ["P"], "call": ["C"], "condor": ["P", "C"]}[structure]
        legs: list[Any] = [pick(bars, sym, entry, exp, S, r, delta, width_frac, step, T) for r in rights]
        if any(l is None for l in legs):
            continue
        nlegs = 2 * len(legs)
        credit = sum(bars[l["short"]][entry] - bars[l["long"]][entry] for l in legs) - nlegs * slip
        w = max(l["w"] for l in legs)
        if credit <= 0.02:
            continue
        risk = w - credit
        pnl, how = None, "expiry"
        later = sorted(d for d in cl if entry < d < exp)
        for d in later:
            try:
                cost = sum(bars[l["short"]][d] - bars[l["long"]][d] for l in legs) + nlegs * slip
            except NO_QUOTE_TODAY:
                continue
            if cost <= credit * (1 - tp):
                pnl, how = credit - cost, "tp"
                break
            if cost >= credit * stop:
                pnl, how = credit - cost, "stop"
                break
        if pnl is None:
            Se = cl[exp]
            pnl = credit - sum(px.intrinsic(Se, l["k"], l["right"]) - px.intrinsic(Se, l["kl"], l["right"]) for l in legs)
        fees = fee * nlegs * (2 if how != "expiry" else 1)
        pnl = max(-w, pnl) - fees / 100
        out.append({"entry": entry, "ror": pnl / risk, "pnl": pnl, "risk": risk, "how": how})
    return out


def book(trades: list[dict[str, Any]], risk_frac: float, tax: float) -> dict[str, Any] | None:
    """Monthly returns of a $1,000-style book: each trade risks risk_frac of equity; cash earns T-bills."""
    months: dict[str, list[float]] = {}
    for t in trades:
        months.setdefault(t["entry"][:7], []).append(t["ror"])
    rets: list[float] = []
    for m in sorted(months):
        r = sum(x * risk_frac for x in months[m]) + RF / 12 * (1 - risk_frac / 2)
        rets.append(r)
    if not rets:
        return None
    gross = st.mean(rets)
    after = gross * (1 - tax)
    return {"months": len(rets), "mean": gross, "sd": st.pstdev(rets), "worst": min(rets),
            "after_tax": after, "pos_months": sum(r > 0 for r in rets) / len(rets)}


if __name__ == "__main__":
    syms = sys.argv[1:] or ["SPY", "QQQ", "IWM"]
    steps = {"SPY": 1, "QQQ": 1, "IWM": 1, "XSP": 1}
    slips = {"SPY": 0.02, "QQQ": 0.02, "IWM": 0.02, "XSP": 0.03}
    TAX_ETF, TAX_1256 = TAX_ETF_SHORT_TERM, TAX_1256_BLEND
    tbill_after = RF / 12 * (1 - TAX_ETF_SHORT_TERM)
    rows: list[dict[str, Any]] = []
    for sym in syms:
        cl, days, raw = build_trades(sym, steps[sym])
        print(f"{sym}: {len(raw)} weekly expiries with option data", flush=True)
        for structure, delta, wf, filt in itertools.product(["put", "condor"], [0.10, 0.16, 0.25], [0.01, 0.02], [None, "vrp", "trend", "vrp+trend"]):
            tr = simulate(sym, cl, raw, steps[sym], structure, delta, wf, slips[sym], 0.05, filt=filt)
            if len(tr) < 20:
                continue
            b = cast(dict[str, Any], book(tr, 0.25, TAX_ETF))
            rows.append({"sym": sym, "structure": structure, "delta": delta, "width": wf, "filter": filt or "-",
                         "n": len(tr), "win": sum(t["pnl"] > 0 for t in tr) / len(tr),
                         "ror": st.mean(t["ror"] for t in tr), **{k: b[k] for k in ("mean", "sd", "worst", "after_tax", "pos_months")},
                         "after_tax_1256": b["mean"] * (1 - TAX_1256)})
    rows.sort(key=lambda r: -r["after_tax"])
    print(f"\nT-bill: {RF / 12:.2%}/month before tax, {tbill_after:.2%} after 32% tax\n")
    print(f"{'sym':4} {'struct':6} {'delta':>5} {'width':>5} {'filter':9} {'n':>4} {'win':>5} {'ror':>6} {'mo_mean':>7} {'mo_sd':>6} {'worst':>7} {'aftTax':>7} {'as1256':>7}")
    for r in rows[:25]:
        print(f"{r['sym']:4} {r['structure']:6} {r['delta']:5.2f} {r['width']:5.0%} {r['filter']:9} {r['n']:4d} {r['win']:5.0%} {r['ror']:+6.1%} "
              f"{r['mean']:+7.2%} {r['sd']:6.2%} {r['worst']:+7.2%} {r['after_tax']:+7.2%} {r['after_tax_1256']:+7.2%}")
    json.dump(rows, open(os.path.join(HERE, "research", f"backtest_results_{'_'.join(syms)}.json"), "w"), indent=1)
    print(f"\n{len(rows)} strategies; beat T-bills after tax: {sum(r['after_tax'] > tbill_after for r in rows)}")
