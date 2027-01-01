"""R17: Thompson sampling over spread width x short delta, inside the hard rules; every setting also runs a shadow book."""
import copy
import datetime as dt
import hashlib
import json
import math
import os
import random
from types import ModuleType
from typing import Any

from contracts.contract import Snapshot

PRIOR_MEAN, PRIOR_VAR, NOISE_VAR = 0.0, 0.25, 0.25
SHADOW_WEIGHT = 0.5
REWARD_CLIP = 1.5
EXTRA_WIDTH_IF_EXACT_STRIKE_MISSING = 1


def arms(cfg: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for w in cfg["lever_widths"]:
        for d in cfg["lever_deltas"]:
            out.append({"id": f"w{w:g}-d{int(round(d * 100))}", "width": w, "delta": d})
    return out


def arm_cfg(cfg: dict[str, Any], arm: dict[str, Any]) -> dict[str, Any]:
    c = copy.deepcopy(cfg)
    c["width"] = arm["width"]
    c["max_width"] = arm["width"] + EXTRA_WIDTH_IF_EXACT_STRIKE_MISSING
    c["debit_width"] = arm["width"]
    c["short_delta_ladder"] = [arm["delta"]]
    return c


def _append(path: str, row: dict[str, Any]) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a") as f:
        f.write(json.dumps(row, sort_keys=True) + "\n")


def read_log(path: str) -> list[dict[str, Any]]:
    if not os.path.exists(path):
        return []
    with open(path) as f:
        return [json.loads(x) for x in f if x.strip()]


def log_decision(state_dir: str, row: dict[str, Any]) -> None:
    _append(os.path.join(state_dir, "decisions.jsonl"), row)


def scenario_of(metrics: dict[str, Any] | None) -> str | None:
    if not metrics or not metrics.get("regime"):
        return None
    return f"{metrics['regime']}|{metrics.get('trend') or 'flat'}"


def log_reward(state_dir: str, date: str, arm_id: str, source: str, closed: dict[str, Any]) -> dict[str, Any]:
    risk = max(closed.get("max_loss") or 0, 1e-9)
    reward = max(-REWARD_CLIP, min(REWARD_CLIP, closed["pnl"] / risk))
    row = {"date": date, "arm": arm_id, "source": source, "pnl": closed["pnl"], "max_loss": closed.get("max_loss"),
           "reward": round(reward, 4), "weight": 1.0 if source == "live" else SHADOW_WEIGHT,
           "structure": closed.get("structure"), "exit_rule": (closed.get("close_reason") or ["?"])[0],
           "scenario": closed.get("scenario")}
    _append(os.path.join(state_dir, "rewards.jsonl"), row)
    return row


def _posterior(rows: list[dict[str, Any]], arm_id: str, mean0: float, var0: float, scenario: str | None = None) -> dict[str, Any]:
    prec, num, n_live, n_shadow, pnl = 1 / var0, mean0 / var0, 0, 0, 0.0
    for r in rows:
        if r["arm"] != arm_id or (scenario is not None and r.get("scenario") != scenario):
            continue
        prec += r["weight"] / NOISE_VAR
        num += r["weight"] * r["reward"] / NOISE_VAR
        n_live += r["source"] == "live"
        n_shadow += r["source"] == "shadow"
        pnl += r["pnl"] if r["source"] == "live" else 0.0
    return {"mean": round(num / prec, 4), "sd": round(math.sqrt(1 / prec), 4), "n_live": n_live,
            "n_shadow": n_shadow, "n": n_live + n_shadow, "live_pnl": round(pnl, 2)}


def status_of(b: dict[str, Any]) -> str:
    if b["n"] >= 8 and b["mean"] + b["sd"] < 0:
        return "retired"
    if b["n"] >= 5 and b["mean"] > 0:
        return "preferred"
    return "probation"


def beliefs(cfg: dict[str, Any], state_dir: str, scenario: str | None = None) -> dict[str, dict[str, Any]]:
    """All-scenario belief per arm; with a scenario, that belief becomes the prior for the scenario's own."""
    rows = read_log(os.path.join(state_dir, "rewards.jsonl"))
    out = {}
    for a in arms(cfg):
        g = _posterior(rows, a["id"], PRIOR_MEAN, PRIOR_VAR)
        if scenario is None:
            out[a["id"]] = g
            continue
        sc = _posterior(rows, a["id"], g["mean"], max(g["sd"] ** 2, 0.04), scenario)
        sc["global_mean"], sc["status"] = g["mean"], status_of(sc)
        out[a["id"]] = sc
    return out


def playbook(cfg: dict[str, Any], state_dir: str) -> dict[str, list[dict[str, Any]]]:
    rows = read_log(os.path.join(state_dir, "rewards.jsonl"))
    scen = sorted({r["scenario"] for r in rows if r.get("scenario")})
    book = {}
    for sc in scen:
        b = beliefs(cfg, state_dir, sc)
        ranked = sorted(b.items(), key=lambda kv: -kv[1]["mean"])
        book[sc] = [{"arm": k, **v} for k, v in ranked]
    return book


def choose(feasible_ids: list[str], belief: dict[str, dict[str, Any]], seed_text: str) -> tuple[str | None, dict[str, float]]:
    """Thompson sampling, seeded by the date: same day, same draw."""
    rng = random.Random(int(hashlib.sha256(seed_text.encode()).hexdigest()[:16], 16))
    draws = {aid: round(rng.gauss(belief[aid]["mean"], belief[aid]["sd"]), 4) for aid in sorted(belief)}
    pick = max(feasible_ids, key=lambda a: (draws[a], a)) if feasible_ids else None
    return pick, draws


def run_shadows(state: dict[str, Any], snap: Snapshot, hist: list[dict[str, Any]], today: dt.date, cfg: dict[str, Any], state_dir: str,
                strategy: ModuleType, broker: ModuleType) -> list[dict[str, Any]]:
    """Advance every arm's shadow book one live day: exits first, then a possible entry."""
    books = state.setdefault("shadow_books", {})
    closed_rows = []
    for a in arms(cfg):
        c = arm_cfg(cfg, a)
        b = books.get(a["id"])
        if b is None:
            b = books[a["id"]] = broker.new_state(c, today.isoformat())
        exits = []
        for pos in list(b["positions"]):
            if today > __import__("datetime").date.fromisoformat(pos["expiry"]):
                cl = next((h["close"] for h in hist if h["date"] == pos["expiry"]), snap["spot"])
                exits.append(broker.close_position(b, pos, snap, today, c, ["R9", "expired"], settle_spot=cl))
                continue
            do, reason, _ = strategy.decide_exit(pos, snap, today, c)
            if do:
                exits.append(broker.close_position(b, pos, snap, today, c, reason))
        for done in exits:
            closed_rows.append(log_reward(state_dir, today.isoformat(), a["id"], "shadow", done))
        if not exits:
            eq = broker.equity(b, snap)
            d = strategy.decide_entry(snap, hist, {"equity": eq, "cash": b["cash"], "open_positions": len(b["positions"])}, today, c)
            if d["action"] == "open":
                pos = broker.open_position(b, d, snap, today, c, d["reasons"])
                pos["scenario"] = scenario_of(d.get("metrics"))
        b["equity_last"] = broker.equity(b, snap)
        b["events"] = b["events"][-30:]
    return closed_rows
