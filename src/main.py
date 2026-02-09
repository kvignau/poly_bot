#!/usr/bin/env python3
"""
main.py — Point d'entrée de PolyBot.
Orchestre toutes les phases : résolution → apprentissage → collecte → analyse → décision → rapport.
"""

import sys
import os
import logging
import logging.handlers
from datetime import date

# Ajouter le répertoire parent au path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from src import storage, fetcher, analyzer, predictor, simulator, resolver, learner, reporter, notifier, enricher

# --- Logging ---

LOG_DIR = os.path.join(os.path.dirname(__file__), "..", "logs")


def setup_logging():
    os.makedirs(LOG_DIR, exist_ok=True)
    log_file = os.path.join(LOG_DIR, "bot.log")

    formatter = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    # Console
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(logging.INFO)
    console_handler.setFormatter(formatter)

    # Fichier avec rotation
    file_handler = logging.handlers.RotatingFileHandler(
        log_file, maxBytes=10_485_760, backupCount=5, encoding="utf-8"
    )
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(formatter)

    root = logging.getLogger()
    root.setLevel(logging.DEBUG)
    root.addHandler(console_handler)
    root.addHandler(file_handler)


logger = logging.getLogger("polybot")


# --- Phases ---

def phase_resolve() -> dict:
    """Phase 1 : Résoudre les paris en cours."""
    logger.info("=" * 60)
    logger.info("PHASE 1 : Resolution des paris en cours")
    logger.info("=" * 60)
    return resolver.resolve_pending_bets()


def phase_learn() -> tuple[str, float | None]:
    """Phase 2 : Auto-amélioration."""
    logger.info("=" * 60)
    logger.info("PHASE 2 : Auto-amelioration")
    logger.info("=" * 60)
    brier = learner.compute_brier_score()
    memo = learner.generate_learning_memo()
    if memo:
        logger.info(f"Memo d'apprentissage:\n{memo}")
    else:
        logger.info("Pas encore de donnees pour l'auto-amelioration")
    return memo, brier


def phase_enrich():
    """Phase 2b : Enrichissement quotidien des marchés actifs."""
    logger.info("=" * 60)
    logger.info("PHASE 2b : Enrichissement des marches actifs")
    logger.info("=" * 60)
    count = enricher.enrich_active_markets()
    logger.info(f"Marches enrichis: {count}")
    return count


def phase_collect() -> list[dict]:
    """Phase 3 : Collecte des marchés géopolitiques."""
    logger.info("=" * 60)
    logger.info("PHASE 3 : Collecte des marches geopolitiques")
    logger.info("=" * 60)
    markets = fetcher.fetch_all_geopolitical_markets(
        min_days=1, max_days=90, min_liquidity=500
    )
    # Sauvegarder les marchés en base
    for m in markets:
        storage.upsert_market(m)
    return markets


def phase_analyze_and_bet(markets: list[dict], learning_memo: str) -> list[dict]:
    """Phase 4+5 : Analyse + décision de paris."""
    logger.info("=" * 60)
    logger.info("PHASE 4-5 : Analyse et decisions de paris")
    logger.info("=" * 60)

    new_bets = []
    today = date.today().isoformat()
    bankroll = storage.get_current_bankroll()

    for i, market in enumerate(markets, 1):
        logger.info(f"[{i}/{len(markets)}] Analyse: {market['question'][:70]}...")

        # Vérifier qu'on n'a pas déjà un pari sur ce marché
        if storage.has_existing_bet(market["id"]):
            logger.debug(f"  -> Pari deja existant, skip")
            continue

        # Vérifier qu'on peut encore parier
        can_bet, reason = simulator.can_place_bet(bankroll)
        if not can_bet:
            logger.warning(f"  -> Impossible de parier: {reason}")
            break

        # S'assurer que le marché est en base (au cas où)
        storage.upsert_market(market)

        # Récupérer le contexte accumulé (enrichissement des jours précédents)
        enriched_context = enricher.get_enriched_context(market["id"])

        # Analyser le marché
        analysis = analyzer.analyze_market(market, learning_memo, enriched_context)
        if not analysis:
            logger.warning(f"  -> Analyse echouee, skip")
            continue

        # Évaluer la prédiction
        prediction = predictor.evaluate_prediction(analysis, market)

        # Sauvegarder la prédiction (même si on ne parie pas)
        pred_data = {
            "market_id": market["id"],
            "run_date": today,
            "bot_probability": prediction["bot_probability"],
            "market_price": prediction["market_price"],
            "chosen_outcome": prediction["chosen_outcome"],
            "edge": prediction["edge"],
            "confidence": prediction["confidence"],
            "analysis": prediction.get("analysis"),
            "learning_memo": learning_memo[:500] if learning_memo else None,
        }
        prediction_id = storage.save_prediction(pred_data)

        # Décider de parier ou non
        if prediction["should_bet"]:
            bet = simulator.simulate_bet(prediction, prediction_id, market)
            if bet:
                new_bets.append(bet)

    logger.info(f"Nouveaux paris du jour: {len(new_bets)}")
    return new_bets


def phase_check_bankroll(resolution_summary: dict) -> tuple[float, str | None]:
    """Phase intermédiaire : Vérifier la bankroll après résolutions."""
    bankroll = storage.get_current_bankroll()
    daily_pnl = resolution_summary.get("pnl", 0)
    status = simulator.check_bankroll_status(bankroll, daily_pnl)

    reset_analysis = None
    if status["needs_reset"]:
        logger.warning("BANKROLL A 0 ! Analyse et reset en cours...")
        reset_analysis = learner.analyze_bankrupt(bankroll)
        # Reset bankroll à 500€
        bankroll = 500.0
    else:
        bankroll = status["bankroll"]

    return bankroll, reset_analysis


def phase_report(resolution_summary: dict, new_bets: list[dict],
                 bankroll: float, brier: float | None,
                 learning_memo: str, reset_analysis: str | None):
    """Phase 7 : Générer et envoyer le rapport."""
    logger.info("=" * 60)
    logger.info("PHASE 7 : Generation du rapport")
    logger.info("=" * 60)

    # Stats quotidiennes
    daily_stats = {
        "run_date": date.today().isoformat(),
        "total_bets_placed": len(new_bets),
        "total_bets_resolved": resolution_summary.get("resolved", 0),
        "bets_won": resolution_summary.get("won", 0),
        "bets_lost": resolution_summary.get("lost", 0),
        "daily_pnl": resolution_summary.get("pnl", 0),
        "bankroll_after": bankroll,
        "brier_score": brier,
    }
    storage.save_daily_stats(daily_stats)

    # Générer le rapport
    report = reporter.generate_daily_report(
        resolution_summary, new_bets, bankroll,
        brier, learning_memo, reset_analysis
    )

    # Envoyer par email
    subject = None
    if reset_analysis:
        subject = "PolyBot - ALERTE : Bankroll a 0 - Reset effectue"
    reporter.send_email_report(report, subject)

    # Envoyer sur Telegram (optionnel)
    notifier.send_telegram_report(report)
    if reset_analysis:
        notifier.send_telegram_alert("ALERTE POLYBOT : Bankroll tombee a 0EUR ! Reset a 500EUR effectue.")

    return report


# --- Main ---

def run():
    """Exécution complète du bot."""
    setup_logging()
    logger.info("=" * 60)
    logger.info(f"POLYBOT - Execution du {date.today().isoformat()}")
    logger.info("=" * 60)

    try:
        # Initialiser la base
        storage.init_db()

        # Phase 1 : Résolution
        resolution_summary = phase_resolve()

        # Vérifier bankroll
        bankroll, reset_analysis = phase_check_bankroll(resolution_summary)

        # Phase 2 : Auto-amélioration
        learning_memo, brier = phase_learn()

        # Phase 2b : Enrichissement des marchés actifs
        phase_enrich()

        # Phase 3 : Collecte
        markets = phase_collect()

        # Phase 4+5 : Analyse + paris
        new_bets = []
        if markets:
            new_bets = phase_analyze_and_bet(markets, learning_memo)
        else:
            logger.warning("Aucun marche geopolitique trouve")

        # Recalculer bankroll après nouveaux paris
        bankroll = storage.get_current_bankroll()
        if reset_analysis:
            bankroll = 500.0

        # Phase 7 : Rapport
        phase_report(
            resolution_summary, new_bets, bankroll,
            brier, learning_memo, reset_analysis
        )

        logger.info("=" * 60)
        logger.info("POLYBOT - Execution terminee avec succes")
        logger.info("=" * 60)

    except Exception as e:
        logger.exception(f"ERREUR FATALE: {e}")
        sys.exit(1)


if __name__ == "__main__":
    run()
