"""Dependency-free HTTP smoke test for the containerized draft API."""

from __future__ import annotations

import argparse
import json
import math
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("base_url", help="Local container URL, for example http://127.0.0.1:10000")
    parser.add_argument("--timeout", type=float, default=60,
                        help="Timeout per HTTP request in seconds (default: 60 for cold starts)")
    parser.add_argument("--catalog-hero", default="Dori",
                        help="New catalog hero to exercise as a pick and ban (default: Dori)")
    parser.add_argument("--expected-artifact-sha256",
                        help="Require recommendation responses to identify this serving artifact")
    args = parser.parse_args()
    if not math.isfinite(args.timeout) or args.timeout <= 0:
        parser.error("--timeout must be finite and positive")
    base = args.base_url.rstrip("/")
    opener = build_opener(ProxyHandler({}))

    def request(path: str, payload: dict | None = None, *, headers: dict | None = None):
        data = None if payload is None else json.dumps(payload).encode("utf-8")
        req = Request(
            base + path,
            data=data,
            headers={"Content-Type": "application/json", **(headers or {})},
            method="POST" if payload is not None else "GET",
        )
        with opener.open(req, timeout=args.timeout) as response:
            return response.status, dict(response.headers), json.load(response)

    def check_recommendations(result: dict, state: dict) -> None:
        rows = result["recommendations"]
        assert result["team"] == state["team"] and rows, result
        heroes = [row["hero"] for row in rows]
        unavailable = set().union(
            state.get("blue_picks", []), state.get("red_picks", []),
            state.get("blue_bans", []), state.get("red_bans", []),
        )
        assert len(heroes) == len(set(heroes)) and not unavailable.intersection(heroes), rows
        assert all(isinstance(hero, str) and hero.strip() for hero in heroes), rows
        assert all(type(row["score"]) in (int, float) and math.isfinite(row["score"])
                   for row in rows), rows
        ranks = [row["rank"] for row in rows]
        assert all(type(rank) is int and rank >= 1 for rank in ranks), rows
        assert len(set(ranks)) == len(ranks), rows
        assert all(isinstance(row["reasons"], list)
                   and all(isinstance(reason, str) for reason in row["reasons"])
                   for row in rows), rows
        if args.expected_artifact_sha256:
            assert result["source_provenance"]["artifact_sha256"] == args.expected_artifact_sha256, (
                "Backend serving artifact differs from the release pin"
            )

    assert request("/health")[2] == {"status": "ok"}
    first_ban = {"team": "blue", "top_k": 5, "strict_turn": True}
    check_recommendations(request("/draft/recommend-bans", first_ban)[2], first_ban)
    assert "advisor" in request("/draft/advise-bans", first_ban)[2]

    first_pick = {
        "team": "blue", "top_k": 5, "strict_turn": True,
        "blue_bans": ["Atlas", "Selena", "Fanny"],
        "red_bans": ["Freya", "Marcel", "Melissa"],
    }
    check_recommendations(request("/draft/recommend-picks", first_pick)[2], first_pick)
    assert "advisor" in request("/draft/advise-picks", first_pick)[2]

    catalog_pick = {**first_pick, "team": "red", "blue_picks": [args.catalog_hero]}
    check_recommendations(request("/draft/recommend-picks", catalog_pick)[2], catalog_pick)
    catalog_ban = {"team": "red", "top_k": 5, "strict_turn": True,
                   "blue_bans": [args.catalog_hero]}
    check_recommendations(request("/draft/recommend-bans", catalog_ban)[2], catalog_ban)

    after_r3 = {
        **first_pick, "team": "red",
        "blue_picks": ["Hirara", "Claude", "Gloo"],
        "red_picks": ["Paquito", "Belerick", "Minotaur"],
    }
    try:
        request("/draft/recommend-picks", after_r3)
    except HTTPError as error:
        assert error.code == 422, error.code
    else:
        raise AssertionError("R4 accepted only six completed bans")
    after_r3["blue_bans"] += ["Mathilda", "Zhuxin"]
    after_r3["red_bans"] += ["Alice", "Uranus"]
    check_recommendations(request("/draft/recommend-picks", after_r3)[2], after_r3)

    preflight = Request(
        base + "/draft/recommend-picks",
        headers={
            "Origin": "https://djsudartha.github.io",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
        method="OPTIONS",
    )
    with opener.open(preflight, timeout=args.timeout) as response:
        assert response.status == 200
        assert response.headers["Access-Control-Allow-Origin"] == "https://djsudartha.github.io"
    print(f"PASS: health, picks, bans, advice, {args.catalog_hero} pick/ban acceptance, "
          "exclusions, R4 boundary, and production CORS")


if __name__ == "__main__":
    main()
