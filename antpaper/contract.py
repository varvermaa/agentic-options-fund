"""Generated from schema.graphql by ops/generate_contract.py; edit the schema instead."""

from typing import Annotated, Any, Literal, NamedTuple, NotRequired, TypedDict


class Range(NamedTuple):
    min: float
    max: float


type Right = Literal["P", "C"]


type Strategy = Literal["BULL_PUT_SPREAD", "BEAR_CALL_SPREAD"]


type Verdict = Literal["APPROVE", "VETO"]


type ReplyStatus = Literal["done", "question", "blocked"]


type ExitRule = Literal["TAKE_PROFIT", "STOP_LOSS", "DTE_EXIT"]


class Quote(TypedDict):
    bid: float
    ask: float


class Option(TypedDict):
    symbol: str
    expiry: str
    right: Right
    strike: float
    bid: float
    ask: float
    iv: NotRequired[float | None]
    delta: NotRequired[float | None]


class Snapshot(TypedDict):
    spot: float
    asof: NotRequired[str | None]
    options: list[Option]


class Candidate(TypedDict):
    ticker: str
    sector: str
    strategy: Strategy
    expiration: str
    dte: int
    short_strike: float
    long_strike: float
    short_symbol: str
    long_symbol: str
    short_delta: float
    short_quote: list[float]
    long_quote: list[float]
    credit_mid: float
    credit_limit: float
    width: float
    credit_frac: float
    max_loss_per_contract: float
    breakeven: float
    pop_approx: float
    short_vs_low20: NotRequired[float | None]
    short_vs_high20: NotRequired[float | None]
    iv30: float
    rv30: float
    iv_rv_spread: float
    max_contracts: NotRequired[int | None]
    look_up: NotRequired[list[str] | None]
    metrics: NotRequired[Any | None]


class Decision(TypedDict):
    ticker: str
    strategy: Strategy
    expiration: str
    short_strike: float
    long_strike: float
    decision: Verdict
    confidence_score: Annotated[float, Range(0, 100)]
    binary_catalyst_detected: bool
    sector: str
    veto_reasons: list[str]
    concise_rationale: str
    strategy_id: NotRequired[str | None]
    strategy_name: NotRequired[str | None]


class OpenRisk(TypedDict):
    ticker: str
    sector: str
    max_loss: float
    source: NotRequired[str | None]


class Spread(TypedDict):
    ticker: str
    sector: str
    expiry: str
    right: Right
    short_symbol: str
    long_symbol: str
    short_strike: float
    long_strike: float
    contracts: int
    entry_credit: float
    width: float
    max_loss: float


class ClosedTrade(TypedDict):
    scenario: str
    pnl: float
    date: NotRequired[str | None]
    ticker: NotRequired[str | None]
    rule: NotRequired[ExitRule | None]
    contracts: NotRequired[int | None]


class Day(TypedDict):
    screened: bool
    debriefed: bool
    actions: list[str]
    guardrail_note: NotRequired[str | None]
    next: NotRequired[str | None]
    ant: NotRequired[str | None]
    spy: NotRequired[str | None]
    reserve: NotRequired[str | None]


class ScreenMetrics(TypedDict):
    spot: NotRequired[float | None]
    iv30: NotRequired[float | None]
    rv30: NotRequired[float | None]
    iv_rv_spread: NotRequired[float | None]
    trend: NotRequired[str | None]


class Veto(TypedDict):
    ticker: str
    sector: str
    code: str
    reasons: list[str]
    metrics: ScreenMetrics


class Event(TypedDict):
    ticker: str
    date: str
    kind: str
    source: NotRequired[str | None]


class Lesson(TypedDict):
    id: str
    date: str
    seats: list[str]
    lesson: str
    evidence: str
    enforced_by: NotRequired[str | None]


class SeatTask(TypedDict):
    goal: str
    done_when: str
    answer: Any
    context: NotRequired[Any | None]
    limits: NotRequired[Any | None]
    scenario: NotRequired[str | None]
    tickers: NotRequired[list[str] | None]


class Evidence(TypedDict):
    claim: str
    source: str


class SeatReply(TypedDict):
    id: str
    status: ReplyStatus
    evidence: list[Evidence]
    assumed: list[str]
    against: str
    answer: Any
    check: str
    confidence: Annotated[float, Range(0, 100)]
    ask: NotRequired[list[str] | None]
    files_read: list[str]
    next_time: str
