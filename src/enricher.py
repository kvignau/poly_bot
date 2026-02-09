"""
enricher.py — Enrichissement quotidien des données pour les marchés actifs.
Chaque jour, récupère de nouveaux articles et données pour les marchés
sur lesquels le bot a des paris en cours, afin d'accumuler du contexte
et améliorer les analyses futures.
"""

import logging
from datetime import date
from src import storage
from src.analyzer import fetch_gdelt_articles, fetch_newsapi_articles, fetch_metaculus_predictions

logger = logging.getLogger(__name__)


def enrich_active_markets():
    """
    Pour chaque marché avec un pari actif, récupère de nouvelles données
    et les stocke pour enrichir les analyses futures.
    """
    active_ids = storage.get_active_market_ids()
    if not active_ids:
        logger.info("Aucun pari actif — pas d'enrichissement")
        return 0

    today = date.today().isoformat()
    enriched = 0

    for market_id in active_ids:
        market = storage.get_market_by_id(market_id)
        if not market:
            continue

        question = market.get("question", "")
        logger.info(f"Enrichissement: {question[:60]}...")

        # GDELT — articles frais
        gdelt = fetch_gdelt_articles(question, max_articles=5)
        if gdelt:
            summary = _summarize_articles(gdelt)
            storage.save_market_context(
                market_id, today, summary, "GDELT", len(gdelt)
            )
            enriched += 1

        # NewsAPI — articles frais
        newsapi = fetch_newsapi_articles(question, max_articles=3)
        if newsapi:
            summary = _summarize_articles(newsapi)
            storage.save_market_context(
                market_id, today, summary, "NewsAPI", len(newsapi)
            )

        # Metaculus — évolution des prédictions crowd
        metaculus = fetch_metaculus_predictions(question, limit=2)
        if metaculus:
            summary = _summarize_metaculus(metaculus)
            storage.save_market_context(
                market_id, today, summary, "Metaculus", len(metaculus)
            )

    logger.info(f"Enrichissement terminé: {enriched}/{len(active_ids)} marchés enrichis")
    return enriched


def get_enriched_context(market_id: str) -> str:
    """
    Construit un résumé du contexte accumulé pour un marché donné.
    Utilisé par l'analyzer pour injecter du contexte supplémentaire.
    """
    context_entries = storage.get_market_context(market_id, max_days=7)
    if not context_entries:
        return ""

    lines = ["## CONTEXTE ACCUMULE (données des jours précédents)"]
    seen_dates = set()

    for entry in context_entries:
        fetch_date = entry["fetch_date"]
        source = entry["source"]
        summary = entry["articles_summary"]

        if fetch_date not in seen_dates:
            lines.append(f"\n### {fetch_date}")
            seen_dates.add(fetch_date)

        lines.append(f"[{source}] {summary}")

    lines.append(
        "\nUtilise ces données historiques pour détecter des tendances "
        "et évolutions dans le temps."
    )
    return "\n".join(lines)


def _summarize_articles(articles: list[dict]) -> str:
    """Résume une liste d'articles en une ligne concise."""
    titles = [a.get("title", "") for a in articles if a.get("title")]
    if not titles:
        return "Aucun article"
    return " | ".join(titles[:5])


def _summarize_metaculus(predictions: list[dict]) -> str:
    """Résume les prédictions Metaculus."""
    parts = []
    for p in predictions:
        title = p.get("title", "?")
        median = p.get("community_median")
        n = p.get("num_predictions", 0)
        if median is not None:
            parts.append(f"{title}: {median:.0%} ({n} forecasters)")
        else:
            parts.append(f"{title}: prédiction cachée ({n} forecasters)")
    return " | ".join(parts)
