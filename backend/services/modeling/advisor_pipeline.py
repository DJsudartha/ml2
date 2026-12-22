from __future__ import annotations

from typing import Any

from backend.services.llm.ban_advisor import build_ban_advice
from backend.services.llm.pick_advisor import build_pick_advice
from backend.services.modeling.contextual_mvp import (
    recommend_bans as recommend_next_bans,
    recommend_picks as recommend_next_picks,
)


# Exactly what ``from ... import *`` bound before the legacy import became lazy; naming
# ``simulate_ban_sequence`` makes an explicit star import load it through ``__getattr__``.
__all__ = [
    "Any", "advise_bans", "advise_picks", "annotations", "build_ban_advice", "build_pick_advice",
    "recommend_bans", "recommend_next_bans", "recommend_next_picks", "recommend_picks",
    "simulate_ban_sequence",  # noqa: F822  (resolved lazily by __getattr__)
    "simulate_bans",
]


def __getattr__(name: str) -> Any:
    # The retained XGBoost-era simulation (pandas, xgboost, feature stack) is not on the serving
    # path. Keep ``advisor_pipeline.simulate_ban_sequence`` reachable, but load it on first use.
    if name == "simulate_ban_sequence":
        from backend.services.modeling.ban_recommender import simulate_ban_sequence

        return simulate_ban_sequence
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted({*globals(), "simulate_ban_sequence"})


def recommend_bans(
    team: str = "blue",
    blue_picks: list[str] | None = None,
    red_picks: list[str] | None = None,
    blue_bans: list[str] | None = None,
    red_bans: list[str] | None = None,
    top_k: int = 3,
    strict_turn: bool = True,
    rerank_pool_size: int | None = None,
) -> dict[str, Any]:
    return recommend_next_bans(
        blue_picks=blue_picks,
        red_picks=red_picks,
        blue_bans=blue_bans,
        red_bans=red_bans,
        team=team,
        top_k=top_k,
        strict_turn=strict_turn,
        rerank_pool_size=rerank_pool_size,
    )


def advise_bans(
    team: str = "blue",
    blue_picks: list[str] | None = None,
    red_picks: list[str] | None = None,
    blue_bans: list[str] | None = None,
    red_bans: list[str] | None = None,
    top_k: int = 3,
    strict_turn: bool = True,
    rerank_pool_size: int | None = None,
) -> dict[str, Any]:
    recommendation = recommend_bans(
        team=team,
        blue_picks=blue_picks,
        red_picks=red_picks,
        blue_bans=blue_bans,
        red_bans=red_bans,
        top_k=top_k,
        strict_turn=strict_turn,
        rerank_pool_size=rerank_pool_size,
    )
    advisor = build_ban_advice(
        recommendation=recommendation,
        blue_picks=blue_picks,
        red_picks=red_picks,
        blue_bans=blue_bans,
        red_bans=red_bans,
    )
    return {
        "recommendation": recommendation,
        "advisor": advisor,
    }


def recommend_picks(
    team: str = "blue",
    blue_picks: list[str] | None = None,
    red_picks: list[str] | None = None,
    blue_bans: list[str] | None = None,
    red_bans: list[str] | None = None,
    top_k: int = 3,
    strict_turn: bool = True,
    rerank_pool_size: int | None = None,
) -> dict[str, Any]:
    return recommend_next_picks(
        blue_picks=blue_picks,
        red_picks=red_picks,
        blue_bans=blue_bans,
        red_bans=red_bans,
        team=team,
        top_k=top_k,
        strict_turn=strict_turn,
        rerank_pool_size=rerank_pool_size,
    )


def advise_picks(
    team: str = "blue",
    blue_picks: list[str] | None = None,
    red_picks: list[str] | None = None,
    blue_bans: list[str] | None = None,
    red_bans: list[str] | None = None,
    top_k: int = 3,
    strict_turn: bool = True,
    rerank_pool_size: int | None = None,
) -> dict[str, Any]:
    recommendation = recommend_picks(
        team=team,
        blue_picks=blue_picks,
        red_picks=red_picks,
        blue_bans=blue_bans,
        red_bans=red_bans,
        top_k=top_k,
        strict_turn=strict_turn,
        rerank_pool_size=rerank_pool_size,
    )
    advisor = build_pick_advice(
        recommendation=recommendation,
        blue_picks=blue_picks,
        red_picks=red_picks,
        blue_bans=blue_bans,
        red_bans=red_bans,
    )
    return {
        "recommendation": recommendation,
        "advisor": advisor,
    }


def simulate_bans(
    blue_picks: list[str] | None = None,
    red_picks: list[str] | None = None,
    blue_bans: list[str] | None = None,
    red_bans: list[str] | None = None,
    top_k: int = 3,
) -> dict[str, Any]:
    # A name assigned on this module (e.g. monkeypatched) wins, as when it was imported at the top;
    # otherwise load the real simulation now.
    simulate_ban_sequence = globals().get("simulate_ban_sequence") or __getattr__("simulate_ban_sequence")
    return simulate_ban_sequence(
        blue_picks=blue_picks,
        red_picks=red_picks,
        blue_bans=blue_bans,
        red_bans=red_bans,
        top_k=top_k,
    )
