"""Veto-only LLM Advisor and Post-Trade Journal Writer.

Hard boundary: The LLM can ONLY veto a proposed entry or write a post-trade journal note.
It has zero access to broker execution, lot sizing, SL/TP modification, or trade placement.
"""

from __future__ import annotations

import json
import logging
from typing import Optional

import httpx

from victor_bot.config import Settings
from victor_bot.models import AdvisorDecision, BiasState, EntrySignal, Position

logger = logging.getLogger(__name__)


class VetoOnlyAdvisor:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    @property
    def is_active(self) -> bool:
        return bool(self.settings.llm_enabled and self.settings.llm_api_key)

    def review_entry(self, signal: EntrySignal, bias: BiasState, context_note: str = "") -> AdvisorDecision:
        """Ask the LLM whether to VETO a deterministic entry signal. Fails open (veto=False) on error."""
        if not self.is_active:
            return AdvisorDecision(veto=False, reason="LLM advisor disabled")

        prompt = (
            "You are a conservative risk-veto reviewer for a deterministic BTCUSD trading system. "
            "You CANNOT place, enlarge, or modify trades. You may ONLY output JSON: "
            '{"veto": true|false, "reason": "short explanation"}.\n'
            f"Proposed Signal: {signal.model_dump_json()}\n"
            f"Daily Bias: {bias.model_dump_json()}\n"
            f"Context: {context_note}\n"
            "Veto ONLY if there is a clear structural contradiction or extreme anomaly."
        )
        try:
            with httpx.Client(timeout=10.0) as client:
                resp = client.post(
                    f"{self.settings.llm_api_base.rstrip('/')}/chat/completions",
                    headers={"Authorization": f"Bearer {self.settings.llm_api_key}"},
                    json={
                        "model": self.settings.llm_model,
                        "messages": [{"role": "user", "content": prompt}],
                        "temperature": 0.0,
                        "response_format": {"type": "json_object"},
                    },
                )
                resp.raise_for_status()
                content = resp.json()["choices"][0]["message"]["content"]
                parsed = json.loads(content)
                return AdvisorDecision(
                    veto=bool(parsed.get("veto", False)),
                    reason=str(parsed.get("reason", "LLM review")),
                )
        except Exception as exc:
            logger.warning("LLM veto check failed (failing open): %s", exc)
            return AdvisorDecision(veto=False, reason=f"LLM error fallback: {exc}")

    def write_trade_journal(self, pos: Position, bias: Optional[BiasState] = None) -> str:
        """Generate a factual post-trade journal note."""
        base_summary = (
            f"[{pos.opened_at.isoformat()}] {pos.side.value} {pos.lot_size} BTC "
            f"leg=P{pos.pyramid_leg} entry={pos.entry_price:.2f} sl={pos.sl_price:.2f} "
            f"exit={pos.close_price or 0:.2f} pnl={pos.realized_pnl:.2f} USD reason={pos.close_reason}"
        )
        if not self.is_active:
            return base_summary

        prompt = (
            "Write a concise 2-sentence factual post-trade journal entry (no emotions, no trade advice).\n"
            f"Trade: {pos.model_dump_json()}\n"
            f"Bias: {bias.model_dump_json() if bias else 'N/A'}"
        )
        try:
            with httpx.Client(timeout=10.0) as client:
                resp = client.post(
                    f"{self.settings.llm_api_base.rstrip('/')}/chat/completions",
                    headers={"Authorization": f"Bearer {self.settings.llm_api_key}"},
                    json={
                        "model": self.settings.llm_model,
                        "messages": [{"role": "user", "content": prompt}],
                        "temperature": 0.2,
                    },
                )
                resp.raise_for_status()
                return resp.json()["choices"][0]["message"]["content"].strip()
        except Exception as exc:
            logger.warning("LLM journal write failed: %s", exc)
            return base_summary
