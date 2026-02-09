"""
resolver.py — Résolution des paris en cours.
Vérifie via Gamma API si des marchés suivis ont été résolus.
Met à jour le statut des paris (gagné/perdu) et la bankroll.
"""

import logging
from src import storage, fetcher

logger = logging.getLogger(__name__)


def resolve_pending_bets() -> dict:
    """
    Vérifie tous les paris en attente et résout ceux dont le marché est clos.
    Retourne un résumé des résolutions du jour.
    """
    pending_bets = storage.get_pending_bets()
    if not pending_bets:
        logger.info("Aucun pari en attente à résoudre")
        return {"resolved": 0, "won": 0, "lost": 0, "pnl": 0.0}

    logger.info(f"{len(pending_bets)} paris en attente à vérifier")

    resolved = 0
    won = 0
    lost = 0
    total_pnl = 0.0

    # Grouper les paris par market_id pour éviter les appels API dupliqués
    markets_to_check = {}
    for bet in pending_bets:
        mid = bet["market_id"]
        if mid not in markets_to_check:
            markets_to_check[mid] = []
        markets_to_check[mid].append(bet)

    for market_id, bets in markets_to_check.items():
        resolution = fetcher.check_market_resolution(market_id)

        if not resolution or not resolution.get("resolved"):
            continue

        winning_outcome = resolution.get("winning_outcome")
        if not winning_outcome:
            logger.warning(f"Marché {market_id} résolu mais issue gagnante inconnue")
            continue

        # Mettre à jour le marché en base
        storage.mark_market_resolved(
            market_id, winning_outcome, resolution.get("resolved_price", 0)
        )

        # Résoudre chaque pari sur ce marché
        for bet in bets:
            bet_won = bet["chosen_outcome"] == winning_outcome
            storage.resolve_bet(bet["id"], bet_won)

            if bet_won:
                pnl = bet["potential_gain"]
                won += 1
                logger.info(
                    f"GAGNE #{bet['id']} | {bet['chosen_outcome']} | +{pnl:.2f}€"
                )
            else:
                pnl = -bet["stake"]
                lost += 1
                logger.info(
                    f"PERDU #{bet['id']} | Misé {bet['chosen_outcome']}, "
                    f"résultat {winning_outcome} | {pnl:.2f}€"
                )

            total_pnl += pnl
            resolved += 1

    summary = {
        "resolved": resolved,
        "won": won,
        "lost": lost,
        "pnl": round(total_pnl, 2),
    }

    logger.info(
        f"Résolutions: {resolved} paris | {won}W/{lost}L | P&L: {total_pnl:+.2f}€"
    )

    return summary
