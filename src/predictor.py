"""
predictor.py — Calcul de l'edge et décision de pari.
Un pari est déclenché si la confiance >= 7 et qu'un edge positif existe.
"""

import logging

logger = logging.getLogger(__name__)


def evaluate_prediction(analysis: dict, market: dict) -> dict:
    """
    Évalue une prédiction et décide si un pari doit être placé.

    Retourne un dict enrichi avec :
    - edge : différence entre proba bot et prix marché
    - should_bet : True si le pari doit être placé
    - market_price : le prix du marché pour l'issue choisie
    """
    chosen = analysis["chosen_outcome"]
    bot_prob = analysis["bot_probability"]
    confidence = analysis["confidence"]

    prices = market.get("outcome_prices", {})
    market_price = prices.get(chosen, 0.5)

    # L'edge = combien le bot pense que le marché sous-évalue l'issue
    edge = bot_prob - market_price

    # Décision de pari :
    # 1. Confiance >= 7
    # 2. Edge positif (le bot pense que c'est plus probable que le marché)
    # 3. Edge >= 0.05 (au moins 5% de différence pour justifier le pari)
    should_bet = (
        confidence >= 7
        and edge >= 0.05
        and market_price > 0.01  # éviter les marchés à prix quasi-nul
        and market_price < 0.99  # éviter les marchés quasi-certains (pas de valeur)
    )

    result = {
        **analysis,
        "edge": round(edge, 4),
        "market_price": market_price,
        "should_bet": should_bet,
    }

    if should_bet:
        logger.info(
            f"PARI: {market['question'][:60]}... | "
            f"Issue={chosen} | Proba={bot_prob:.0%} vs Marché={market_price:.0%} | "
            f"Edge={edge:.1%} | Confiance={confidence}/10"
        )
    else:
        reason = []
        if confidence < 7:
            reason.append(f"confiance={confidence}<7")
        if edge < 0.05:
            reason.append(f"edge={edge:.1%}<5%")
        logger.debug(
            f"SKIP: {market['question'][:60]}... | {', '.join(reason)}"
        )

    return result
