"""
simulator.py — Simulation des mises et gestion de la bankroll.
Mise fixe de 10€. Max 30 paris simultanés. Les paris sont IMMUABLES.
"""

import logging
from datetime import date
from src import storage

logger = logging.getLogger(__name__)

STAKE = 10.0
MAX_CONCURRENT_BETS = 30


def can_place_bet(bankroll: float) -> tuple[bool, str]:
    """Vérifie si un nouveau pari peut être placé."""
    pending_count = storage.get_pending_bets_count()
    engaged = storage.get_engaged_amount()
    available = bankroll - engaged

    if pending_count >= MAX_CONCURRENT_BETS:
        return False, f"Limite de {MAX_CONCURRENT_BETS} paris simultanés atteinte ({pending_count} en cours)"

    if available < STAKE:
        return False, f"Fonds insuffisants (disponible: {available:.2f}€, requis: {STAKE:.2f}€)"

    return True, "OK"


def simulate_bet(prediction: dict, prediction_id: int, market: dict) -> dict | None:
    """
    Simule un pari de 10€. Le pari est VERROUILLÉ définitivement.
    Retourne le pari créé ou None si impossible.
    """
    bankroll = storage.get_current_bankroll()

    # Vérifier si on peut parier
    can_bet, reason = can_place_bet(bankroll)
    if not can_bet:
        logger.warning(f"Pari refusé: {reason}")
        return None

    # Vérifier qu'on n'a pas déjà un pari sur ce marché
    if storage.has_existing_bet(market["id"]):
        logger.info(f"Pari déjà existant pour {market['question'][:50]}...")
        return None

    market_price = prediction["market_price"]
    potential_gain = STAKE / market_price - STAKE

    bet_data = {
        "prediction_id": prediction_id,
        "market_id": market["id"],
        "run_date": date.today().isoformat(),
        "chosen_outcome": prediction["chosen_outcome"],
        "market_price_at_bet": market_price,
        "bot_probability": prediction["bot_probability"],
        "confidence": prediction["confidence"],
        "stake": STAKE,
    }

    bet_id = storage.place_bet(bet_data)

    logger.info(
        f"PARI PLACE #{bet_id} | {market['question'][:50]}... | "
        f"{prediction['chosen_outcome']} @ {market_price:.2f} | "
        f"Gain potentiel: +{potential_gain:.2f}€"
    )

    return {
        "bet_id": bet_id,
        "stake": STAKE,
        "potential_gain": potential_gain,
        **bet_data,
    }


def check_bankroll_status(bankroll: float, daily_pnl: float) -> dict:
    """
    Vérifie l'état de la bankroll après les résolutions du jour.
    Si bankroll <= 0, déclenche le processus de reset.
    """
    new_bankroll = bankroll + daily_pnl

    if new_bankroll <= 0:
        return {
            "status": "bankrupt",
            "bankroll": new_bankroll,
            "needs_reset": True,
        }

    engaged = storage.get_engaged_amount()
    available = new_bankroll - engaged

    return {
        "status": "active",
        "bankroll": new_bankroll,
        "engaged": engaged,
        "available": available,
        "needs_reset": False,
    }
