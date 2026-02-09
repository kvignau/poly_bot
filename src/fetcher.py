"""
fetcher.py — Récupération des marchés géopolitiques actifs sur Polymarket.
Utilise la Gamma API (gratuite, sans authentification).
"""

import requests
import json
import logging
from datetime import datetime, timedelta
from typing import Optional

logger = logging.getLogger(__name__)

GAMMA_URL = "https://gamma-api.polymarket.com"

# Tags Polymarket
TAG_GEOPOLITICS = 100265
TAG_POLITICS = 2


def fetch_markets(tag_id: int, min_days: int = 1, max_days: int = 90,
                  min_liquidity: float = 500, limit: int = 100) -> list[dict]:
    """Récupère les marchés actifs pour un tag donné avec filtres de résolution."""
    now = datetime.now()
    min_date = (now + timedelta(days=min_days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    max_date = (now + timedelta(days=max_days)).strftime("%Y-%m-%dT%H:%M:%SZ")

    params = {
        "tag_id": tag_id,
        "closed": "false",
        "active": "true",
        "end_date_min": min_date,
        "end_date_max": max_date,
        "liquidity_num_min": min_liquidity,
        "order": "volume",
        "ascending": "false",
        "limit": limit,
    }

    try:
        resp = requests.get(f"{GAMMA_URL}/markets", params=params, timeout=30)
        resp.raise_for_status()
        markets_raw = resp.json()
    except requests.RequestException as e:
        logger.error(f"Erreur lors de la récupération des marchés (tag={tag_id}): {e}")
        return []

    markets = []
    for m in markets_raw:
        try:
            market = _parse_market(m, tag_id)
            if market:
                markets.append(market)
        except Exception as e:
            logger.warning(f"Impossible de parser le marché {m.get('id', '?')}: {e}")

    logger.info(f"Tag {tag_id}: {len(markets)} marchés récupérés")
    return markets


def fetch_all_geopolitical_markets(min_days: int = 1, max_days: int = 90,
                                    min_liquidity: float = 500) -> list[dict]:
    """Récupère les marchés géopolitiques + politiques, dédupliqués."""
    all_markets = {}

    for tag_id in [TAG_GEOPOLITICS, TAG_POLITICS]:
        markets = fetch_markets(tag_id, min_days, max_days, min_liquidity)
        for m in markets:
            if m["id"] not in all_markets:
                all_markets[m["id"]] = m

    result = list(all_markets.values())
    logger.info(f"Total marchés géopolitiques uniques: {len(result)}")
    return result


def check_market_resolution(market_id: str) -> Optional[dict]:
    """Vérifie si un marché a été résolu."""
    try:
        resp = requests.get(f"{GAMMA_URL}/markets/{market_id}", timeout=15)
        resp.raise_for_status()
        data = resp.json()
    except requests.RequestException as e:
        logger.error(f"Erreur vérification résolution marché {market_id}: {e}")
        return None

    if not data:
        return None

    closed = data.get("closed", False)
    resolved_price = data.get("resolvedPrice")

    if closed and resolved_price is not None:
        outcomes = json.loads(data.get("outcomes", "[]")) if isinstance(data.get("outcomes"), str) else data.get("outcomes", [])
        outcome_prices = json.loads(data.get("outcomePrices", "[]")) if isinstance(data.get("outcomePrices"), str) else data.get("outcomePrices", [])

        winning_outcome = None
        if outcome_prices:
            for i, price in enumerate(outcome_prices):
                if float(price) >= 0.95 and i < len(outcomes):
                    winning_outcome = outcomes[i]
                    break

        return {
            "resolved": True,
            "winning_outcome": winning_outcome,
            "resolved_price": float(resolved_price) if resolved_price else None,
        }

    return {"resolved": False}


def get_market_current_price(market_id: str) -> Optional[dict]:
    """Récupère les prix actuels d'un marché."""
    try:
        resp = requests.get(f"{GAMMA_URL}/markets/{market_id}", timeout=15)
        resp.raise_for_status()
        data = resp.json()
    except requests.RequestException as e:
        logger.error(f"Erreur récupération prix marché {market_id}: {e}")
        return None

    if not data:
        return None

    outcomes = json.loads(data.get("outcomes", "[]")) if isinstance(data.get("outcomes"), str) else data.get("outcomes", [])
    outcome_prices = json.loads(data.get("outcomePrices", "[]")) if isinstance(data.get("outcomePrices"), str) else data.get("outcomePrices", [])

    prices = {}
    for i, outcome in enumerate(outcomes):
        if i < len(outcome_prices):
            prices[outcome] = float(outcome_prices[i])

    return prices


def _parse_market(raw: dict, tag_id: int) -> Optional[dict]:
    """Parse un marché brut de la Gamma API en format standardisé."""
    market_id = raw.get("id")
    question = raw.get("question")
    if not market_id or not question:
        return None

    outcomes = raw.get("outcomes", "[]")
    if isinstance(outcomes, str):
        outcomes = json.loads(outcomes)

    outcome_prices = raw.get("outcomePrices", "[]")
    if isinstance(outcome_prices, str):
        outcome_prices = json.loads(outcome_prices)

    prices = {}
    for i, outcome in enumerate(outcomes):
        if i < len(outcome_prices):
            prices[outcome] = float(outcome_prices[i])

    slug = raw.get("slug", "")
    url = f"https://polymarket.com/event/{slug}" if slug else ""

    category = "geopolitics" if tag_id == TAG_GEOPOLITICS else "politics"

    return {
        "id": str(market_id),
        "question": question,
        "url": url,
        "category": category,
        "outcomes": json.dumps(outcomes),
        "outcome_prices": prices,
        "end_date": raw.get("endDate", ""),
        "volume": float(raw.get("volume", 0) or 0),
        "liquidity": float(raw.get("liquidity", 0) or 0),
    }
