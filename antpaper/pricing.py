"""Black-Scholes helpers (no external dependencies)."""
import math


def ncdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def intrinsic(S: float, K: float, right: str) -> float:
    return max(0.0, S - K) if right == "C" else max(0.0, K - S)


def bs_price(S: float, K: float, T: float, r: float, iv: float | None, right: str) -> float:
    if T <= 0 or iv is None or iv <= 0:
        return intrinsic(S, K, right)
    st = iv * math.sqrt(T)
    d1 = (math.log(S / K) + (r + iv * iv / 2) * T) / st
    d2 = d1 - st
    if right == "C":
        return S * ncdf(d1) - K * math.exp(-r * T) * ncdf(d2)
    return K * math.exp(-r * T) * ncdf(-d2) - S * ncdf(-d1)


def bs_delta(S: float, K: float, T: float, r: float, iv: float | None, right: str) -> float:
    if T <= 0 or iv is None or iv <= 0:
        if right == "C":
            return 1.0 if S > K else 0.0
        return -1.0 if S < K else 0.0
    d1 = (math.log(S / K) + (r + iv * iv / 2) * T) / (iv * math.sqrt(T))
    return ncdf(d1) if right == "C" else ncdf(d1) - 1.0


def implied_vol(price: float | None, S: float, K: float, T: float, r: float, right: str) -> float | None:
    """Bisection; returns None when the price is at or below intrinsic value."""
    if price is None or T <= 0 or price <= intrinsic(S, K, right) + 1e-6:
        return None
    lo, hi = 0.01, 5.0
    for _ in range(100):
        mid = (lo + hi) / 2
        if bs_price(S, K, T, r, mid, right) < price:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def prob_above(S: float, K: float, T: float, r: float, iv: float | None) -> float:
    """Risk-neutral chance the price ends above K (lognormal, flat vol)."""
    if T <= 0 or iv is None or iv <= 0:
        return 1.0 if S > K else 0.0
    st = iv * math.sqrt(T)
    return ncdf((math.log(S / K) + (r - iv * iv / 2) * T) / st)
