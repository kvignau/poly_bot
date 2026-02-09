"""
reporter.py — Génération de rapports quotidiens (Markdown + email).
"""

import os
import smtplib
import logging
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from datetime import date, timedelta
from src import storage

logger = logging.getLogger(__name__)

REPORTS_DIR = os.path.join(os.path.dirname(__file__), "..", "data", "reports")


def generate_daily_report(
    resolution_summary: dict,
    new_bets: list[dict],
    bankroll: float,
    brier_score: float | None,
    learning_memo: str,
    reset_analysis: str | None = None,
) -> str:
    """Génère le rapport Markdown quotidien."""
    today = date.today()
    today_str = today.strftime("%d/%m/%Y")

    # Stats par période
    stats_today = storage.get_stats_period(today.isoformat(), today.isoformat())
    week_start = (today - timedelta(days=today.weekday())).isoformat()
    stats_week = storage.get_stats_period(week_start, today.isoformat())
    month_start = today.replace(day=1).isoformat()
    stats_month = storage.get_stats_period(month_start, today.isoformat())
    stats_total = storage.get_stats_period("2000-01-01", today.isoformat())

    # Paris du jour et résolutions
    today_new_bets = storage.get_today_new_bets()
    today_resolutions = storage.get_today_resolutions()

    engaged = storage.get_engaged_amount()
    available = bankroll - engaged
    pending_count = storage.get_pending_bets_count()

    lines = []
    lines.append(f"# PolyBot — Rapport du {today_str}")
    lines.append("")

    # Bankroll
    lines.append(f"## Bankroll : {bankroll:.2f}EUR")
    lines.append(f"- Engagé : {engaged:.2f}EUR ({pending_count} paris en cours)")
    lines.append(f"- Disponible : {available:.2f}EUR")
    lines.append("")

    # Reset ?
    if reset_analysis:
        lines.append("## ALERTE : Bankroll tombée a 0EUR - Reset effectue")
        lines.append("")
        lines.append(reset_analysis)
        lines.append("")
        lines.append("La bankroll a ete reinitialise a 500EUR.")
        lines.append("")

    # Nouveaux paris
    lines.append("## Nouveaux paris du jour")
    if today_new_bets:
        lines.append("")
        lines.append("| # | Marche | Issue | Cote | Proba Bot | Edge | Conf. | Mise | Gain pot. |")
        lines.append("|---|--------|-------|------|-----------|------|-------|------|-----------|")
        total_stake = 0.0
        total_gain = 0.0
        for i, bet in enumerate(today_new_bets, 1):
            q = bet.get("question", "?")[:60]
            url = bet.get("url", "")
            link = f"[{q}]({url})" if url else q
            outcome = bet.get("chosen_outcome", "?")
            price = bet.get("market_price_at_bet", 0)
            prob = bet.get("bot_probability", 0)
            edge = prob - price
            conf = bet.get("confidence", 0)
            stake = bet.get("stake", 10.0)
            gain = bet.get("potential_gain", 0)
            total_stake += stake
            total_gain += gain
            lines.append(
                f"| {i} | {link} | {outcome} | {price:.2f} | {prob:.0%} | {edge:+.0%} | {conf}/10 | {stake:.2f}€ | +{gain:.2f}€ |"
            )
        lines.append(
            f"| | | | | | | **Total** | **{total_stake:.2f}€** | **+{total_gain:.2f}€** |"
        )
    else:
        lines.append("Aucun nouveau pari aujourd'hui.")
    lines.append("")

    # Résolutions
    lines.append("## Resolutions du jour")
    if today_resolutions:
        lines.append("")
        lines.append("| Marche | Resultat | Mise | P&L |")
        lines.append("|--------|----------|------|-----|")
        for bet in today_resolutions:
            q = bet.get("question", "?")[:60]
            status = bet.get("status", "?")
            pnl = bet.get("result_pnl", 0)
            icon = "Gagne" if status == "won" else "Perdu"
            lines.append(f"| {q} | {icon} | 10EUR | {pnl:+.2f}EUR |")
    else:
        lines.append("Aucune resolution aujourd'hui.")
    lines.append("")

    # Performance
    lines.append("## Performance")
    lines.append("")
    lines.append("| Periode | Paris | Gagnes | Perdus | P&L | ROI |")
    lines.append("|---------|-------|--------|--------|-----|-----|")
    _add_stats_row(lines, "Aujourd'hui", stats_today)
    _add_stats_row(lines, "Cette semaine", stats_week)
    _add_stats_row(lines, "Ce mois", stats_month)
    _add_stats_row(lines, "Total", stats_total)
    lines.append("")

    # Auto-amélioration
    lines.append("## Auto-amelioration")
    if brier_score is not None:
        lines.append(f"- Brier Score : {brier_score:.4f}")
    else:
        lines.append("- Brier Score : pas encore de donnees")

    if learning_memo:
        lines.append("")
        for line in learning_memo.split("\n"):
            lines.append(f"  {line}")
    lines.append("")

    report = "\n".join(lines)

    # Sauvegarder le fichier
    os.makedirs(REPORTS_DIR, exist_ok=True)
    filepath = os.path.join(REPORTS_DIR, f"{today.isoformat()}.md")
    with open(filepath, "w", encoding="utf-8") as f:
        f.write(report)

    logger.info(f"Rapport sauvegarde: {filepath}")
    return report


def send_email_report(report: str, subject: str | None = None):
    """Envoie le rapport par email via Gmail SMTP."""
    password = os.environ.get("POLYBOT_GMAIL_APP_PASSWORD")
    if not password:
        logger.warning(
            "POLYBOT_GMAIL_APP_PASSWORD non defini. Email non envoye. "
            "Configurez un App Password Gmail: https://myaccount.google.com/apppasswords"
        )
        return False

    sender = "kvignau@gmail.com"
    recipient = "kvignau@gmail.com"
    today_str = date.today().strftime("%d/%m/%Y")

    if not subject:
        subject = f"PolyBot - Rapport du {today_str}"

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = recipient

    # Version texte
    msg.attach(MIMEText(report, "plain", "utf-8"))

    try:
        with smtplib.SMTP("smtp.gmail.com", 587) as server:
            server.starttls()
            server.login(sender, password)
            server.send_message(msg)
        logger.info(f"Email envoye a {recipient}")
        return True
    except Exception as e:
        logger.error(f"Erreur envoi email: {e}")
        return False


def _add_stats_row(lines: list, label: str, stats: dict):
    total = stats.get("total", 0)
    won = stats.get("won", 0)
    lost = stats.get("lost", 0)
    pnl = stats.get("pnl", 0)
    roi = stats.get("roi", 0)
    lines.append(
        f"| {label} | {total} | {won} | {lost} | {pnl:+.2f}EUR | {roi:+.1f}% |"
    )
