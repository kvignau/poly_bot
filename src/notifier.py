"""
notifier.py — Notifications Telegram (optionnel).
Envoie le rapport quotidien sur Telegram en plus de l'email.
Nécessite POLYBOT_TELEGRAM_TOKEN et POLYBOT_TELEGRAM_CHAT_ID.
"""

import os
import requests
import logging

logger = logging.getLogger(__name__)

TELEGRAM_API = "https://api.telegram.org"


def send_telegram_report(report: str) -> bool:
    """Envoie le rapport Markdown sur Telegram."""
    token = os.environ.get("POLYBOT_TELEGRAM_TOKEN")
    chat_id = os.environ.get("POLYBOT_TELEGRAM_CHAT_ID")

    if not token or not chat_id:
        logger.debug("Telegram non configuré (POLYBOT_TELEGRAM_TOKEN / POLYBOT_TELEGRAM_CHAT_ID)")
        return False

    # Telegram a une limite de 4096 caractères par message
    # Découper si nécessaire
    chunks = _split_message(report, max_len=4000)

    success = True
    for chunk in chunks:
        ok = _send_message(token, chat_id, chunk)
        if not ok:
            success = False

    if success:
        logger.info("Rapport envoyé sur Telegram")
    return success


def send_telegram_alert(message: str) -> bool:
    """Envoie une alerte courte sur Telegram (ex: bankroll à 0)."""
    token = os.environ.get("POLYBOT_TELEGRAM_TOKEN")
    chat_id = os.environ.get("POLYBOT_TELEGRAM_CHAT_ID")

    if not token or not chat_id:
        return False

    return _send_message(token, chat_id, message)


def _send_message(token: str, chat_id: str, text: str) -> bool:
    """Envoie un message via l'API Telegram Bot."""
    url = f"{TELEGRAM_API}/bot{token}/sendMessage"

    payload = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "Markdown",
        "disable_web_page_preview": True,
    }

    try:
        resp = requests.post(url, json=payload, timeout=15)
        resp.raise_for_status()
        data = resp.json()
        if not data.get("ok"):
            logger.warning(f"Telegram API erreur: {data.get('description')}")
            return False
        return True
    except requests.RequestException as e:
        logger.error(f"Telegram erreur: {e}")
        return False


def _split_message(text: str, max_len: int = 4000) -> list[str]:
    """Découpe un message long en plusieurs parties."""
    if len(text) <= max_len:
        return [text]

    chunks = []
    lines = text.split("\n")
    current = ""

    for line in lines:
        if len(current) + len(line) + 1 > max_len:
            if current:
                chunks.append(current)
            current = line
        else:
            current = current + "\n" + line if current else line

    if current:
        chunks.append(current)

    return chunks
