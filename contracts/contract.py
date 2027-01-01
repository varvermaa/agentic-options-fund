"""Generated from contracts/schema.graphql by contracts/generate_contract.py; edit the schema instead."""

from typing import Annotated, Any, Literal, NamedTuple, NotRequired, TypedDict


class Range(NamedTuple):
    min: float
    max: float


type Right = Literal["P", "C"]


type Strategy = Literal["BULL_PUT_SPREAD", "BEAR_CALL_SPREAD"]


type Verdict = Literal["APPROVE", "VETO"]


type ReplyStatus = Literal["done", "question", "blocked"]


type LessonStatus = Literal["trial", "trusted"]


type IdeaStatus = Literal["new", "testing", "failed", "passed", "rejected", "adopted"]


type StrategyStatus = Literal["waiting", "testing", "unproven", "failed", "rejected", "passed"]


type ExitRule = Literal["TAKE_PROFIT", "STOP_LOSS", "DTE_EXIT"]


type RiskOpinion = Literal["PASS", "VETO", "ASK", "NONE"]


type LegSide = Literal["buy", "sell"]


type SpreadStatus = Literal["open", "closed"]


type Unit = Literal["percent", "dollars", "count", "ratio"]


type Evaluation = Literal["stored_rows", "live_prices", "options_arrived"]


type EventKind = Literal["MISSING", "DIFFERENT", "UNREADABLE"]


type CallOutcome = Literal["ANSWERED", "REFUSED", "CUT_OFF", "FAILED"]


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


class RiskReview(TypedDict):
    by: str
    verdict: RiskOpinion
    reason: str
    manager_reply: NotRequired[str | None]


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
    risk_review: NotRequired[RiskReview | None]


class DataCheckRow(TypedDict):
    date: str
    time: str
    ticker: str
    short_age: NotRequired[float | None]
    long_age: NotRequired[float | None]
    missing: list[str]
    options_listed: NotRequired[int | None]
    options_missing: NotRequired[int | None]
    options_received: int
    options_incomplete: int
    passed: bool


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


class EarningsDate(TypedDict):
    date: str
    confirmed: bool
    checked: str
    source: str


class EventCalendar(TypedDict):
    note: str
    macro_days: int
    max_age_days: int
    no_earnings: list[str]
    earnings: Any
    events: list[Event]


class Lesson(TypedDict):
    id: str
    date: str
    seats: list[str]
    lesson: str
    evidence: str
    enforced_by: NotRequired[str | None]
    strategies: NotRequired[list[str] | None]
    retired: NotRequired[str | None]
    status: NotRequired[LessonStatus | None]
    proof: NotRequired[list[str] | None]
    proposed_by: NotRequired[str | None]
    challenged_by: NotRequired[str | None]
    retest: NotRequired[str | None]


class Source(TypedDict):
    title: str
    url: str
    read: str


class Idea(TypedDict):
    id: str
    date: str
    sources: list[Source]
    claim: str
    rule: str
    status: IdeaStatus
    note: str


class WorkResult(TypedDict):
    date: str
    seat: str
    task: str
    outcome: str
    next_time: str


class RunTotals(TypedDict):
    closed: int
    open: int
    pnl: float


class ExperimentResult(TypedDict):
    run: str
    days: NotRequired[int | None]
    base: NotRequired[RunTotals | None]
    new: NotRequired[RunTotals | None]
    verdict: str


class Experiment(TypedDict):
    id: str
    registered: str
    metric: str
    change: Any
    hypothesis: str
    results: list[ExperimentResult]
    strategies: NotRequired[list[str] | None]


class StrategyRecord(TypedDict):
    name: str
    bet: str
    how: str
    status: StrategyStatus
    verdict: str
    source: str


class RefusedTrade(TypedDict):
    id: str
    date: str
    ticker: str
    strategy: Strategy
    short_symbol: str
    long_symbol: str
    short_strike: float
    long_strike: float
    expiry: str
    credit: float
    reason: str
    closed: NotRequired[str | None]
    rule: NotRequired[ExitRule | None]
    result: NotRequired[float | None]


class Mistake(TypedDict):
    id: str
    date: str
    what: str
    warned_by: NotRequired[str | None]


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


class TradeLeg(TypedDict):
    symbol: str
    side: LegSide
    intent: str
    price: float


class TradeRow(TypedDict):
    order_id: str
    filled_at: str
    ticker: str
    contracts: int
    net_per_share: float
    opens: bool
    test: bool
    legs: list[TradeLeg]


class PositionRow(TypedDict):
    date: str
    symbol: str
    quantity: float
    entry_price: float
    value: float
    profit: float
    mid: NotRequired[float | None]


class ExitRow(TypedDict):
    order_id: str
    opened_by: str
    date: str
    ticker: str
    legs: str
    contracts: int
    entry_per_share: float
    exit_per_share: float
    fees: float
    profit: float


class DecisionRow(TypedDict):
    date: str
    ticker: str
    decision: str
    reason: str


class BacktestRow(TypedDict):
    experiment_id: str
    run: str
    verdict: str
    strategies: list[str]


class ExperimentRow(TypedDict):
    experiment_id: str
    registered: str
    metric: str
    hypothesis: str
    change: Any
    runs: int


class ExpenseRow(TypedDict):
    order_id: str
    date: str
    week: str
    amount: float
    fund: str


class PayoffPoint(TypedDict):
    price: float
    profit: float


class WebSpread(TypedDict):
    id: str
    ticker: str
    status: SpreadStatus
    legs: str
    opened: str
    closed: NotRequired[str | None]
    expiry: str
    contracts: int
    entry_per_share: float
    fees: float
    max_profit: float
    max_loss: float
    break_even: float
    payoff: list[PayoffPoint]
    profit_now: NotRequired[float | None]
    days_left: NotRequired[int | None]
    result: NotRequired[float | None]


class WebHolding(TypedDict):
    name: str
    what: str
    value: float


class DayRow(TypedDict):
    date: str
    value: float
    low: NotRequired[float | None]
    market: NotRequired[float | None]
    decision: NotRequired[str | None]
    cash: NotRequired[float | None]
    t_bills: NotRequired[float | None]
    updated: NotRequired[str | None]


class MissedRow(TypedDict):
    trade: str
    cause: str
    dollars: float


class BillRow(TypedDict):
    read_on: str
    since: str
    total: float


class PaperTradeRow(TypedDict):
    trade_id: str
    ticker: str
    setting: str
    opened: str
    structure: str
    strikes: str
    expiry: str
    contracts: int
    entry_per_share: float
    status: SpreadStatus
    closed: NotRequired[str | None]
    result: NotRequired[float | None]


class ScoreLine(TypedDict):
    id: str
    name: str
    value: NotRequired[float | None]
    unit: Unit
    target: NotRequired[float | None]
    met: NotRequired[bool | None]


class StrategyResult(TypedDict):
    name: str
    closed: int
    won: int
    revenue: float


class MissedLoss(TypedDict):
    cause: str
    trades: int
    dollars: float


class LimitLine(TypedDict):
    id: str
    name: str
    value: float
    unit: Unit


class LadderStep(TypedDict):
    closed_trades: int
    risk: float


class RunningCosts(TypedDict):
    since: str
    claude_monthly: float
    claude: float
    aws: NotRequired[float | None]
    aws_read_on: NotRequired[str | None]
    models_this_month: float
    models_monthly_cap: float
    total: NotRequired[float | None]
    per_trade: NotRequired[float | None]


class EventRow(TypedDict):
    event_id: str
    date: str
    time: str
    table: str
    row_key: str
    kind: EventKind
    differences: Any


class ScoreRow(TypedDict):
    date: str
    evaluation: Evaluation
    passed: int
    of: int
    oldest_quote: NotRequired[float | None]


class EvaluationLine(TypedDict):
    date: str
    evaluation: Evaluation
    passed: int
    of: int
    share: float
    target: float
    met: bool
    oldest_quote: NotRequired[float | None]


class AiCallRow(TypedDict):
    call_id: str
    time: str
    task: str
    model: str
    tokens_in: int
    tokens_out: int
    cost: float
    outcome: CallOutcome


class WorkerAnswer(TypedDict):
    task: str
    by: str
    answer: NotRequired[str | None]
    why: str


class AlertRow(TypedDict):
    alert_id: str
    time: str
    text: str


class LessonRow(TypedDict):
    agent: str
    lesson_id: str
    lesson: str
    evidence: str
    status: str
    retest: NotRequired[str | None]


class WebData(TypedDict):
    updated: str
    value: float
    start_value: float
    profit: float
    weekly_cost: float
    cost_paid: float
    strategy: str
    no_trade_reason: NotRequired[str | None]
    holdings: list[WebHolding]
    history: list[DayRow]
    spreads: list[WebSpread]
    paper_rule: NotRequired[str | None]
    scorecard: list[ScoreLine]
    strategies: list[StrategyResult]
    missed: list[MissedLoss]
    limits: list[LimitLine]
    ladder: list[LadderStep]
    paper_trades: list[PaperTradeRow]
    running_costs: RunningCosts
    evaluations: list[EvaluationLine]
    alerts: list[AlertRow]
    realized: float
    unrealized: NotRequired[float | None]
