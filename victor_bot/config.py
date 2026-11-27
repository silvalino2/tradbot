"""All strategy, broker, risk, and deployment configuration via environment variables.

Every numeric threshold not explicitly specified in the Victor Protocol is tagged
`PROPOSED, NOT FROM PROTOCOL` and can be overridden via `VICTOR_*` environment variables.
"""

from enum import Enum
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class SessionMode(str, Enum):
    PROTOCOL = "protocol_sessions"
    UNRESTRICTED_24_5 = "unrestricted_24_5"
    UNRESTRICTED_24_7 = "unrestricted_24_7"


class FridayCutoffMode(str, Enum):
    CLOSE_BEFORE_CUTOFF = "close_before_cutoff"
    HOLD_UNCHANGED = "hold_unchanged"


class TP1Mode(str, Enum):
    PARTIAL_CLOSE = "partial_close"
    MOVE_ALL_TO_BE = "move_all_to_be"


class EntryMode(str, Enum):
    MARKET_ON_H1_CLOSE = "market_on_h1_close"
    LIMIT_ORDER_AT_ZONE = "limit_order_at_zone"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # === Mode & Deployment ===
    victor_mode: str = Field(default="paper", alias="VICTOR_MODE")  # paper | live
    victor_log_level: str = Field(default="INFO", alias="VICTOR_LOG_LEVEL")
    database_url: str = Field(default="sqlite:///./victor_bot.db", alias="DATABASE_URL")
    victor_api_key: str = Field(default="", alias="VICTOR_API_KEY")

    # === Broker: cTrader Open API (Headway) ===
    ctrader_env: str = Field(default="demo", alias="CTRADER_ENV")  # demo | live
    ctrader_client_id: str = Field(default="", alias="CTRADER_CLIENT_ID")
    ctrader_client_secret: str = Field(default="", alias="CTRADER_CLIENT_SECRET")
    ctrader_access_token: str = Field(default="", alias="CTRADER_ACCESS_TOKEN")
    ctrader_account_id: int = Field(default=0, alias="CTRADER_ACCOUNT_ID")
    victor_symbol: str = Field(default="XAUUSD", alias="VICTOR_SYMBOL")

    # === Broker Instrument Specs (XAUUSD standard 100oz/lot; live mode queries cTrader API) ===
    tick_size: float = Field(default=0.01, alias="VICTOR_TICK_SIZE")
    contract_size: float = Field(default=100.0, alias="VICTOR_CONTRACT_SIZE")
    value_per_dollar_per_lot: float = Field(default=100.0, alias="VICTOR_VALUE_PER_DOLLAR_PER_LOT")
    min_lot: float = Field(default=0.01, alias="VICTOR_MIN_LOT")
    lot_step: float = Field(default=0.01, alias="VICTOR_LOT_STEP")
    max_lot: float = Field(default=100.0, alias="VICTOR_MAX_LOT")
    btc_24_7: bool = Field(default=False, alias="VICTOR_BTC_24_7")

    # === Account & Sizing ===
    account_currency: str = Field(default="USD", alias="VICTOR_ACCOUNT_CURRENCY")
    starting_balance: float = Field(default=10000.0, alias="VICTOR_STARTING_BALANCE")
    standard_lot: float = Field(default=0.01, alias="VICTOR_STANDARD_LOT")

    # === Time & Session Config (All internal timestamps UTC; WAT = UTC+1, no DST) ===
    d1_close_hour_utc: int = Field(default=0, alias="VICTOR_D1_CLOSE_HOUR_UTC")
    london_open_utc_hour: int = Field(default=8, alias="VICTOR_LONDON_OPEN_UTC_HOUR")  # 09:00 WAT
    london_open_utc_minute: int = Field(default=0, alias="VICTOR_LONDON_OPEN_UTC_MINUTE")
    london_end_utc_hour: int = Field(default=12, alias="VICTOR_LONDON_END_UTC_HOUR")  # 13:00 WAT | PROPOSED, NOT FROM PROTOCOL
    london_end_utc_minute: int = Field(default=0, alias="VICTOR_LONDON_END_UTC_MINUTE")
    ny_open_utc_hour: int = Field(default=13, alias="VICTOR_NY_OPEN_UTC_HOUR")  # 14:00 WAT
    ny_open_utc_minute: int = Field(default=0, alias="VICTOR_NY_OPEN_UTC_MINUTE")
    session_open_blackout_minutes: int = Field(default=30, alias="VICTOR_SESSION_OPEN_BLACKOUT_MINUTES")
    daily_cutoff_utc_hour: int = Field(default=21, alias="VICTOR_DAILY_CUTOFF_UTC_HOUR")  # 22:00 WAT
    daily_cutoff_utc_minute: int = Field(default=0, alias="VICTOR_DAILY_CUTOFF_UTC_MINUTE")
    friday_cutoff_utc_hour: int = Field(default=15, alias="VICTOR_FRIDAY_CUTOFF_UTC_HOUR")  # 16:00 WAT
    friday_cutoff_utc_minute: int = Field(default=0, alias="VICTOR_FRIDAY_CUTOFF_UTC_MINUTE")

    # === XAUUSD Price Distances (USD moves, 1 pip/point = $1.00) — Victor Protocol v2.0 ===
    standard_sl_distance: float = Field(default=20.0, alias="VICTOR_STANDARD_SL_DISTANCE")  # 20 pips ($20)
    breakeven_trigger_distance: float = Field(default=30.0, alias="VICTOR_BREAKEVEN_TRIGGER_DISTANCE")  # 30 pips ($30)
    wick_buffer_distance: float = Field(default=5.0, alias="VICTOR_WICK_BUFFER_DISTANCE")  # 5 pips ($5)
    round_number_grid: float = Field(default=100.0, alias="VICTOR_ROUND_NUMBER_GRID")  # $100 levels
    round_number_buffer: float = Field(default=10.0, alias="VICTOR_ROUND_NUMBER_BUFFER")  # 10 pips ($10)
    high_vol_sl_distance: float = Field(default=28.0, alias="VICTOR_HIGH_VOL_SL_DISTANCE")  # 25-30 pips ($28)
    tp_round_number_offset: float = Field(default=12.0, alias="VICTOR_TP_ROUND_NUMBER_OFFSET")  # 10-15 pips ($12)
    max_zone_width: float = Field(default=35.0, alias="VICTOR_MAX_ZONE_WIDTH")  # 30-40 points ($35)
    no_chase_distance: float = Field(default=30.0, alias="VICTOR_NO_CHASE_DISTANCE")  # 30 points ($30)
    trail_giveback: float = Field(default=50.0, alias="VICTOR_TRAIL_GIVEBACK")  # 50 points ($50)

    # === Measurable Signal Parameters — ALL PROPOSED, NOT FROM PROTOCOL ===
    atr_period: int = Field(default=14, alias="VICTOR_ATR_PERIOD")  # PROPOSED, NOT FROM PROTOCOL
    pivot_left_bars: int = Field(default=3, alias="VICTOR_PIVOT_LEFT_BARS")  # PROPOSED, NOT FROM PROTOCOL
    pivot_right_bars: int = Field(default=3, alias="VICTOR_PIVOT_RIGHT_BARS")  # PROPOSED, NOT FROM PROTOCOL
    d1_momentum_max_retrace_bars: int = Field(default=2, alias="VICTOR_D1_MOMENTUM_MAX_RETRACE_BARS")  # PROPOSED, NOT FROM PROTOCOL
    d1_reversal_body_ratio: float = Field(default=0.60, alias="VICTOR_D1_REVERSAL_BODY_RATIO")  # PROPOSED, NOT FROM PROTOCOL
    consolidation_min_bars: int = Field(default=2, alias="VICTOR_CONSOLIDATION_MIN_BARS")
    consolidation_max_bars: int = Field(default=3, alias="VICTOR_CONSOLIDATION_MAX_BARS")
    consolidation_max_atr_mult: float = Field(default=1.2, alias="VICTOR_CONSOLIDATION_MAX_ATR_MULT")  # PROPOSED, NOT FROM PROTOCOL
    breakout_min_body_ratio: float = Field(default=0.55, alias="VICTOR_BREAKOUT_MIN_BODY_RATIO")  # PROPOSED, NOT FROM PROTOCOL
    entry_min_body_ratio: float = Field(default=0.55, alias="VICTOR_ENTRY_MIN_BODY_RATIO")  # PROPOSED, NOT FROM PROTOCOL
    entry_min_wick_ratio: float = Field(default=0.50, alias="VICTOR_ENTRY_MIN_WICK_RATIO")  # PROPOSED, NOT FROM PROTOCOL
    indecision_max_body_ratio: float = Field(default=0.25, alias="VICTOR_INDECISION_MAX_BODY_RATIO")  # PROPOSED, NOT FROM PROTOCOL
    indecision_consecutive_bars: int = Field(default=3, alias="VICTOR_INDECISION_CONSECUTIVE_BARS")
    high_vol_atr_percentile: float = Field(default=80.0, alias="VICTOR_HIGH_VOL_ATR_PERCENTILE")  # PROPOSED, NOT FROM PROTOCOL
    high_vol_atr_lookback_bars: int = Field(default=2160, alias="VICTOR_HIGH_VOL_ATR_LOOKBACK_BARS")  # 90d H1 | PROPOSED, NOT FROM PROTOCOL
    high_vol_post_news_hours: int = Field(default=4, alias="VICTOR_HIGH_VOL_POST_NEWS_HOURS")  # PROPOSED, NOT FROM PROTOCOL

    # === Reversal Exit Parameters — ALL PROPOSED, NOT FROM PROTOCOL ===
    massive_wick_atr_mult: float = Field(default=1.5, alias="VICTOR_MASSIVE_WICK_ATR_MULT")  # PROPOSED, NOT FROM PROTOCOL
    massive_wick_ratio: float = Field(default=0.60, alias="VICTOR_MASSIVE_WICK_RATIO")  # PROPOSED, NOT FROM PROTOCOL
    sweep_snapback_max_bars: int = Field(default=2, alias="VICTOR_SWEEP_SNAPBACK_MAX_BARS")  # PROPOSED, NOT FROM PROTOCOL
    counter_candle_min_body_ratio: float = Field(default=0.55, alias="VICTOR_COUNTER_CANDLE_MIN_BODY_RATIO")  # PROPOSED, NOT FROM PROTOCOL
    counter_candle_count: int = Field(default=3, alias="VICTOR_COUNTER_CANDLE_COUNT")
    significant_profit_sl_mult: float = Field(default=1.5, alias="VICTOR_SIGNIFICANT_PROFIT_SL_MULT")  # PROPOSED, NOT FROM PROTOCOL

    # === News Windows (Protocol) ===
    news_flat_before_minutes: int = Field(default=30, alias="VICTOR_NEWS_FLAT_BEFORE_MINUTES")
    news_reenter_after_minutes: int = Field(default=20, alias="VICTOR_NEWS_REENTER_AFTER_MINUTES")
    jolts_avoid_before_minutes: int = Field(default=15, alias="VICTOR_JOLTS_AVOID_BEFORE_MINUTES")

    # === Hard Risk Controls (Non-Overridable) ===
    max_pyramid_positions: int = Field(default=3, alias="VICTOR_MAX_PYRAMID_POSITIONS")
    daily_profit_target_sl_mult: float = Field(default=3.0, alias="VICTOR_DAILY_PROFIT_TARGET_SL_MULT")
    max_consecutive_losses_per_day: int = Field(default=2, alias="VICTOR_MAX_CONSECUTIVE_LOSSES_PER_DAY")
    loss_cooldown_minutes: int = Field(default=30, alias="VICTOR_LOSS_COOLDOWN_MINUTES")
    weekly_loss_limit_pct: float = Field(default=0.05, alias="VICTOR_WEEKLY_LOSS_LIMIT_PCT")
    weekly_loss_lockout_trading_days: int = Field(default=3, alias="VICTOR_WEEKLY_LOSS_LOCKOUT_DAYS")
    tp1_partial_close_fraction: float = Field(default=0.5, alias="VICTOR_TP1_PARTIAL_CLOSE_FRACTION")  # PROPOSED, NOT FROM PROTOCOL

    # === Strategy Variant Switches ===
    session_mode: SessionMode = Field(default=SessionMode.PROTOCOL, alias="VICTOR_SESSION_MODE")
    friday_cutoff_mode: FridayCutoffMode = Field(default=FridayCutoffMode.CLOSE_BEFORE_CUTOFF, alias="VICTOR_FRIDAY_CUTOFF_MODE")
    tp1_mode: TP1Mode = Field(default=TP1Mode.MOVE_ALL_TO_BE, alias="VICTOR_TP1_MODE")
    entry_mode: EntryMode = Field(default=EntryMode.MARKET_ON_H1_CLOSE, alias="VICTOR_ENTRY_MODE")

    # === Backtest Friction Assumptions (XAUUSD) — PROPOSED, NOT FROM PROTOCOL ===
    weekday_spread_usd: float = Field(default=0.25, alias="VICTOR_WEEKDAY_SPREAD_USD")  # 2.5 pips | PROPOSED, NOT FROM PROTOCOL
    weekend_spread_usd: float = Field(default=0.50, alias="VICTOR_WEEKEND_SPREAD_USD")  # 5.0 pips | PROPOSED, NOT FROM PROTOCOL
    slippage_usd: float = Field(default=0.10, alias="VICTOR_SLIPPAGE_USD")  # 1.0 pip | PROPOSED, NOT FROM PROTOCOL

    # === Veto-Only LLM Advisor ===
    llm_enabled: bool = Field(default=False, alias="LLM_ENABLED")
    llm_api_base: str = Field(default="https://api.openai.com/v1", alias="LLM_API_BASE")
    llm_api_key: str = Field(default="", alias="LLM_API_KEY")
    llm_model: str = Field(default="gpt-4o-mini", alias="LLM_MODEL")
