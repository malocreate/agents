"""
OpenClaw <-> Polymarket Skim Bot Bridge

Provides the interface for OpenClaw agents to send trade recommendations
to the Polymarket Skim Bot's approval queue.

The skim bot runs as a separate service (see malocreate/poly-maker/polymarket-skim-bot/).
This module sends recommendations to the bot's /api/openclaw/recommend endpoint.

Expected trade recommendation format:
{
    "condition_id": str,       # Polymarket market condition ID
    "question": str,           # Market question
    "recommended_side": str,   # "YES" or "NO"
    "recommended_token": str,  # Token ID to buy
    "probability": float,      # Estimated probability (0.0-1.0)
    "confidence": float,       # Agent confidence (0.0-1.0)
    "bet_size": float,         # Suggested USDC amount (capped at $20 by bot)
    "reasoning": str,          # Agent's reasoning
    "agent_id": str,           # Which agent made this recommendation
    "timestamp": str,          # ISO timestamp
}
"""

import logging
import re
from datetime import datetime, timezone
from typing import Any

import httpx

logger = logging.getLogger("openclaw.skim_bot_bridge")

# Default skim bot URL (local development)
DEFAULT_SKIM_BOT_URL = "http://127.0.0.1:8888"

# Validation constants
_VALID_SIDES = {"YES", "NO"}
_MAX_BET = 20.0


def _validate_recommendation(rec: dict) -> dict:
    """
    Validate a trade recommendation before sending to the skim bot.
    Performs client-side validation to catch issues early.
    """
    if not isinstance(rec, dict):
        raise ValueError(f"Recommendation must be a dict, got {type(rec).__name__}")

    required = ["condition_id", "recommended_side", "recommended_token", "probability", "bet_size"]
    for field in required:
        if field not in rec:
            raise ValueError(f"Missing required field: {field}")

    if not isinstance(rec["condition_id"], str):
        raise ValueError("condition_id must be a string")

    if rec["recommended_side"] not in _VALID_SIDES:
        raise ValueError(f"recommended_side must be YES or NO, got {rec['recommended_side']}")

    if not isinstance(rec["recommended_token"], str):
        raise ValueError("recommended_token must be a string")

    prob = rec["probability"]
    if not isinstance(prob, (int, float)) or not (0 <= prob <= 1):
        raise ValueError(f"probability must be a float between 0 and 1, got {prob}")

    bet = rec["bet_size"]
    if not isinstance(bet, (int, float)) or bet <= 0 or bet > _MAX_BET:
        raise ValueError(f"bet_size must be between 0 and {_MAX_BET}, got {bet}")

    return rec


class SkimBotBridge:
    """
    Bridge between OpenClaw agents and the Polymarket Skim Bot.

    Usage:
        bridge = SkimBotBridge()
        result = bridge.send_recommendation({
            "condition_id": "0xabc...",
            "recommended_side": "YES",
            "recommended_token": "token123",
            "probability": 0.92,
            "bet_size": 15.0,
            "question": "Will X happen?",
            "confidence": 0.85,
            "reasoning": "Analysis indicates...",
            "agent_id": "forecaster-v1",
        })
    """

    def __init__(self, bot_url: str = DEFAULT_SKIM_BOT_URL):
        self.bot_url = bot_url.rstrip("/")
        self._client = httpx.Client(timeout=10.0)

    def send_recommendation(self, recommendation: dict) -> dict:
        """
        Send a validated trade recommendation to the skim bot.

        Returns the bot's response (trade details if accepted).
        Raises ValueError on validation failure, httpx errors on network failure.
        """
        validated = _validate_recommendation(recommendation)

        # Add timestamp if not present
        if "timestamp" not in validated:
            validated["timestamp"] = datetime.now(timezone.utc).isoformat()

        url = f"{self.bot_url}/api/openclaw/recommend"
        response = self._client.post(url, json={"recommendation": validated})
        response.raise_for_status()

        result = response.json()
        logger.info(
            "Recommendation sent: %s %s (status=%s)",
            validated.get("recommended_side"),
            validated.get("question", "")[:40],
            result.get("status"),
        )
        return result

    def get_bot_status(self) -> dict:
        """Check the skim bot's current status."""
        url = f"{self.bot_url}/api/status"
        response = self._client.get(url)
        response.raise_for_status()
        return response.json()

    def get_pending_trades(self) -> list[dict]:
        """Get the list of trades currently pending approval in the bot."""
        url = f"{self.bot_url}/api/trades/pending"
        response = self._client.get(url)
        response.raise_for_status()
        return response.json().get("trades", [])

    def close(self):
        """Close the HTTP client."""
        self._client.close()
