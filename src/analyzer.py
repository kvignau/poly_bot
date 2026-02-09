"""
analyzer.py — Analyse des marchés via GDELT + NewsAPI (actualités) +
Metaculus (prédictions crowd) + Claude CLI (raisonnement).
Utilise subprocess pour appeler claude -p (couvert par le plan MAX x5).
"""

import subprocess
import requests
import re
import json
import os
import logging
from typing import Optional

logger = logging.getLogger(__name__)

GDELT_URL = "https://api.gdeltproject.org/api/v2/doc/doc"
NEWSAPI_URL = "https://newsapi.org/v2/everything"
METACULUS_URL = "https://www.metaculus.com/api2/questions/"


# --- Sources de données ---

def analyze_market(market: dict, learning_memo: str = "",
                   enriched_context: str = "") -> Optional[dict]:
    """Analyse complète d'un marché : articles + crowd predictions + contexte accumulé + Claude."""
    question = market["question"]
    prices = market.get("outcome_prices", {})
    end_date = market.get("end_date", "")

    # 1. Articles GDELT
    gdelt_articles = fetch_gdelt_articles(question)

    # 2. Articles NewsAPI (optionnel)
    newsapi_articles = fetch_newsapi_articles(question)

    # 3. Prédictions Metaculus (optionnel)
    metaculus_data = fetch_metaculus_predictions(question)

    # 4. Combiner les sources
    all_articles = gdelt_articles + newsapi_articles
    articles_summary = _format_articles(all_articles)
    metaculus_summary = _format_metaculus(metaculus_data)

    # 5. Construire le prompt pour Claude (avec contexte accumulé)
    prompt = _build_analysis_prompt(
        question, prices, end_date, articles_summary,
        metaculus_summary, learning_memo, enriched_context
    )

    # 6. Appeler Claude via CLI
    result = call_claude(prompt)
    if not result:
        return None

    # 7. Parser la réponse
    return _parse_claude_response(result, market)


def fetch_gdelt_articles(query: str, max_articles: int = 10) -> list[dict]:
    """Récupère des articles pertinents via GDELT DOC 2.0 API."""
    clean_query = query.replace("?", "").replace("Will ", "").replace("will ", "")
    clean_query = re.sub(r'[^\w\s]', ' ', clean_query, flags=re.ASCII)
    clean_query = re.sub(r'\s+', ' ', clean_query).strip()
    words = [w for w in clean_query.split() if len(w) > 2][:8]
    search_term = " ".join(words)

    params = {
        "query": search_term,
        "mode": "ArtList",
        "maxrecords": max_articles,
        "format": "json",
        "sort": "DateDesc",
        "timespan": "4w",
    }

    try:
        resp = requests.get(GDELT_URL, params=params, timeout=20)
        resp.raise_for_status()
        content_type = resp.headers.get("Content-Type", "")
        if "json" not in content_type:
            return []
        data = resp.json()
    except (requests.RequestException, json.JSONDecodeError):
        return []

    articles = []
    for art in data.get("articles", []):
        articles.append({
            "title": art.get("title", ""),
            "source": art.get("domain", ""),
            "date": art.get("seendate", ""),
            "origin": "GDELT",
        })

    logger.info(f"GDELT: {len(articles)} articles")
    return articles


def fetch_newsapi_articles(query: str, max_articles: int = 5) -> list[dict]:
    """Récupère des articles via NewsAPI (optionnel, nécessite POLYBOT_NEWSAPI_KEY)."""
    api_key = os.environ.get("POLYBOT_NEWSAPI_KEY")
    if not api_key:
        return []

    clean_query = query.replace("?", "").replace("Will ", "")
    words = clean_query.split()[:6]
    search_term = " ".join(words)

    params = {
        "q": search_term,
        "sortBy": "relevancy",
        "pageSize": max_articles,
        "language": "en",
        "apiKey": api_key,
    }

    try:
        resp = requests.get(NEWSAPI_URL, params=params, timeout=15)
        resp.raise_for_status()
        data = resp.json()
    except (requests.RequestException, json.JSONDecodeError):
        return []

    if data.get("status") != "ok":
        return []

    articles = []
    for art in data.get("articles", []):
        articles.append({
            "title": art.get("title", ""),
            "source": art.get("source", {}).get("name", ""),
            "date": art.get("publishedAt", ""),
            "origin": "NewsAPI",
        })

    logger.info(f"NewsAPI: {len(articles)} articles")
    return articles


def fetch_metaculus_predictions(query: str, limit: int = 3) -> list[dict]:
    """Cherche des questions similaires sur Metaculus et récupère les prédictions crowd."""
    clean_query = query.replace("?", "").replace("Will ", "")
    words = clean_query.split()[:5]
    search_term = " ".join(words)

    # Nouvelle API Metaculus (v3)
    params = {
        "search": search_term,
        "statuses": "open",
        "limit": limit,
        "forecast_type": "binary",
    }

    try:
        resp = requests.get("https://www.metaculus.com/api/posts/", params=params, timeout=15)
        resp.raise_for_status()
        data = resp.json()
    except (requests.RequestException, json.JSONDecodeError):
        return []

    results_list = data.get("results", [])
    predictions = []
    for post in results_list:
        question = post.get("question") or {}
        agg = question.get("aggregations") or {}
        rw = agg.get("recency_weighted") or {}
        latest = rw.get("latest")
        n_forecasters = post.get("nr_forecasters", 0)

        prediction_entry = {
            "title": post.get("title", ""),
            "num_predictions": n_forecasters,
        }

        # Les prédictions community sont parfois cachées (cp_reveal_time)
        if latest:
            centers = latest.get("centers", [])
            if centers:
                prediction_entry["community_median"] = centers[0]

        predictions.append(prediction_entry)

    if predictions:
        logger.info(f"Metaculus: {len(predictions)} questions similaires trouvées")
    return predictions


# --- Claude CLI ---

def call_claude(prompt: str) -> Optional[str]:
    """Appelle Claude via le CLI (subprocess). Couvert par le plan MAX x5."""
    try:
        result = subprocess.run(
            ["claude", "-p", prompt, "--output-format", "text"],
            capture_output=True,
            text=True,
            timeout=120,
        )

        if result.returncode != 0:
            logger.error(f"Claude CLI erreur (code {result.returncode}): {result.stderr[:500]}")
            return None

        response = result.stdout.strip()
        if not response:
            logger.warning("Claude CLI: réponse vide")
            return None

        return response

    except subprocess.TimeoutExpired:
        logger.error("Claude CLI: timeout (120s)")
        return None
    except FileNotFoundError:
        logger.error("Claude CLI non trouvé. Vérifier que 'claude' est dans le PATH.")
        return None
    except Exception as e:
        logger.error(f"Claude CLI erreur inattendue: {e}")
        return None


# --- Prompt building ---

def _build_analysis_prompt(question: str, prices: dict, end_date: str,
                           articles: str, metaculus: str,
                           learning_memo: str,
                           enriched_context: str = "") -> str:
    """Construit le prompt d'analyse pour Claude."""
    memo_section = ""
    if learning_memo:
        memo_section = f"""
## MEMO D'AUTO-AMELIORATION (basé sur tes erreurs passées)
{learning_memo}
Tiens compte de ces biais dans ton analyse.
"""

    metaculus_section = ""
    if metaculus and metaculus != "Aucune question similaire trouvée sur Metaculus.":
        metaculus_section = f"""
## PREDICTIONS CROWD (Metaculus)
{metaculus}
Utilise ces prédictions crowd comme référence mais forme ton propre jugement.
"""

    context_section = ""
    if enriched_context:
        context_section = f"\n{enriched_context}\n"

    return f"""Tu es un analyste géopolitique expert spécialisé dans les marchés de prédiction.
Analyse le marché suivant et donne ta prédiction.

## MARCHÉ
Question : {question}
Date de résolution : {end_date}
Cotes actuelles du marché : {json.dumps(prices)}

## ARTICLES RÉCENTS
{articles}
{metaculus_section}{memo_section}{context_section}
## INSTRUCTIONS
1. Analyse le contexte géopolitique de cette question
2. Évalue la probabilité de chaque issue en tenant compte des articles récents
3. Choisis l'issue la plus probable

## FORMAT DE RÉPONSE (JSON strict, rien d'autre)
{{
    "chosen_outcome": "Yes ou No (l'issue que tu prédis)",
    "probability": 0.XX (ta probabilité estimée pour l'issue choisie, entre 0.01 et 0.99),
    "confidence": X (score de 1 à 10),
    "reasoning": "Explication concise de ton raisonnement en 2-3 phrases"
}}

Réponds UNIQUEMENT avec le JSON, sans texte avant ou après."""


# --- Formatting ---

def _format_articles(articles: list[dict]) -> str:
    """Formate les articles pour le prompt."""
    if not articles:
        return "Aucun article récent trouvé."

    lines = []
    for i, art in enumerate(articles, 1):
        origin = f"[{art.get('origin', '?')}]"
        date_str = art.get('date', '')[:10]
        lines.append(f"{i}. {origin} [{date_str}] {art['title']} (source: {art['source']})")

    return "\n".join(lines)


def _format_metaculus(predictions: list[dict]) -> str:
    """Formate les prédictions Metaculus pour le prompt."""
    if not predictions:
        return "Aucune question similaire trouvée sur Metaculus."

    lines = []
    for p in predictions:
        n = p.get("num_predictions", 0)
        median = p.get("community_median")
        if median is not None:
            lines.append(f"- \"{p['title']}\" → crowd: {median:.0%} ({n} forecasters)")
        else:
            lines.append(f"- \"{p['title']}\" ({n} forecasters, prédiction cachée)")

    return "\n".join(lines)


def _parse_claude_response(response: str, market: dict) -> Optional[dict]:
    """Parse la réponse JSON de Claude."""
    text = response.strip()

    json_start = text.find("{")
    json_end = text.rfind("}") + 1

    if json_start == -1 or json_end == 0:
        logger.warning(f"Pas de JSON dans la réponse Claude pour {market['question'][:50]}")
        return None

    json_str = text[json_start:json_end]

    try:
        data = json.loads(json_str)
    except json.JSONDecodeError as e:
        logger.warning(f"JSON invalide de Claude: {e}")
        return None

    chosen = data.get("chosen_outcome", "")
    probability = data.get("probability")
    confidence = data.get("confidence")
    reasoning = data.get("reasoning", "")

    if not chosen or probability is None or confidence is None:
        logger.warning("Réponse Claude incomplète")
        return None

    probability = max(0.01, min(0.99, float(probability)))
    confidence = max(1, min(10, int(confidence)))

    return {
        "chosen_outcome": chosen,
        "bot_probability": probability,
        "confidence": confidence,
        "analysis": reasoning,
    }
