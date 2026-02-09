"""
learner.py — Module d'auto-amélioration du bot.
Calcule le Brier Score, identifie les biais, génère un memo d'apprentissage.
Analyse spéciale en cas de bankroll = 0 (reset).
"""

import logging
from src import storage
from src.analyzer import call_claude

logger = logging.getLogger(__name__)


def compute_brier_score() -> float | None:
    """
    Calcule le Brier Score sur toutes les prédictions résolues.
    BS = (1/N) * sum((proba - outcome)^2)
    Plus bas = meilleur. 0 = parfait, 0.25 = random.
    """
    predictions = storage.get_all_resolved_predictions()
    if not predictions:
        return None

    total = 0.0
    n = 0

    for p in predictions:
        prob = p["bot_probability"]
        chosen = p["chosen_outcome"]
        resolved = p["resolved_outcome"]

        # outcome = 1 si le bot avait raison, 0 sinon
        outcome = 1.0 if chosen == resolved else 0.0
        total += (prob - outcome) ** 2
        n += 1

    if n == 0:
        return None

    score = total / n
    logger.info(f"Brier Score: {score:.4f} (sur {n} prédictions)")
    return round(score, 4)


def generate_learning_memo() -> str:
    """
    Génère un memo d'apprentissage basé sur les erreurs passées.
    Ce memo est injecté dans le prompt de Claude pour l'aider à s'améliorer.
    """
    brier = compute_brier_score()
    errors = storage.get_recent_errors(limit=10)

    if not errors and brier is None:
        return ""  # Pas encore de données

    lines = []

    # Brier Score
    if brier is not None:
        quality = _brier_quality(brier)
        lines.append(f"Brier Score actuel: {brier} ({quality})")
        lines.append("")

    # Analyse des erreurs
    if errors:
        lines.append(f"Dernières erreurs ({len(errors)}):")

        overconfident = 0
        total_errors = len(errors)

        for e in errors:
            prob = e.get("bot_probability", 0)
            confidence = e.get("confidence", 0)
            question = e.get("question", "?")[:80]
            chosen = e.get("chosen_outcome", "?")
            resolved = e.get("resolved_outcome", "?")

            lines.append(
                f"  - '{question}' : prédit {chosen} ({prob:.0%}), "
                f"résultat={resolved}, confiance={confidence}/10"
            )

            if prob > 0.7:
                overconfident += 1

        lines.append("")

        # Biais détectés
        if overconfident > total_errors * 0.5:
            lines.append(
                f"BIAIS DETECTE: Surconfiance - {overconfident}/{total_errors} erreurs "
                f"avaient une probabilité > 70%. Réduis tes estimations de 10-15%."
            )

        # Catégories d'erreurs
        _analyze_error_patterns(errors, lines)

    return "\n".join(lines)


def analyze_bankrupt(bankroll_before: float) -> str:
    """
    Analyse spéciale quand la bankroll tombe à 0.
    Utilise Claude pour comprendre ce qui s'est passé et comment s'améliorer.
    """
    errors = storage.get_recent_errors(limit=20)
    brier = compute_brier_score()

    error_details = []
    for e in errors:
        error_details.append(
            f"- {e.get('question', '?')[:100]}: "
            f"prédit {e.get('chosen_outcome')}, résultat {e.get('resolved_outcome')}, "
            f"proba={e.get('bot_probability', 0):.0%}, confiance={e.get('confidence')}/10"
        )

    prompt = f"""Tu es un analyste de performance pour un bot de prédiction géopolitique.

La bankroll du bot est tombée à 0€ (partant de {bankroll_before:.0f}€).
Brier Score: {brier if brier else 'N/A'}

Voici les dernières erreurs du bot:
{chr(10).join(error_details)}

Analyse:
1. Quels patterns d'erreurs vois-tu ? (surconfiance, biais géographique, etc.)
2. Quelles catégories de paris le bot perd-il le plus ?
3. Quelles améliorations concrètes recommandes-tu ?
4. Le seuil de confiance (actuellement >= 7) devrait-il être relevé ?

Réponds de manière concise et actionnable (max 300 mots)."""

    analysis = call_claude(prompt)
    if not analysis:
        analysis = (
            "Analyse automatique indisponible. "
            "La bankroll est tombée à 0€. Reset automatique à 500€. "
            "Le seuil de confiance sera relevé temporairement."
        )

    # Sauvegarder le reset
    storage.save_bankroll_reset(analysis, bankroll_before)

    logger.warning(f"BANKROLL RESET: {bankroll_before:.2f}€ → 500€")
    logger.info(f"Analyse de reset:\n{analysis}")

    return analysis


def _brier_quality(score: float) -> str:
    if score < 0.1:
        return "excellent"
    elif score < 0.15:
        return "bon"
    elif score < 0.2:
        return "correct"
    elif score < 0.25:
        return "moyen - à améliorer"
    else:
        return "mauvais - biais importants"


def _analyze_error_patterns(errors: list[dict], lines: list[str]):
    """Identifie les patterns dans les erreurs."""
    # Vérifier si le bot perd plus sur Yes ou No
    yes_errors = sum(1 for e in errors if e.get("chosen_outcome") == "Yes")
    no_errors = sum(1 for e in errors if e.get("chosen_outcome") == "No")

    if yes_errors > no_errors * 2 and yes_errors > 3:
        lines.append(
            f"BIAIS DETECTE: Tu prédis trop souvent 'Yes' ({yes_errors} erreurs Yes "
            f"vs {no_errors} No). Sois plus sceptique sur les événements positifs."
        )
    elif no_errors > yes_errors * 2 and no_errors > 3:
        lines.append(
            f"BIAIS DETECTE: Tu prédis trop souvent 'No' ({no_errors} erreurs No "
            f"vs {yes_errors} Yes). Sois plus ouvert aux événements possibles."
        )

    # Vérifier les paris à faible edge
    low_edge = [e for e in errors if abs(e.get("bot_probability", 0) - e.get("market_price_at_bet", 0.5)) < 0.1]
    if len(low_edge) > len(errors) * 0.4:
        lines.append(
            "BIAIS DETECTE: Trop de paris avec un faible edge (<10%). "
            "Augmente le seuil minimum d'edge."
        )
