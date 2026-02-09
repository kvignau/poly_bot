"""
storage.py — Module de stockage SQLite pour PolyBot.
Gère la persistance des marchés, prédictions, paris et statistiques.
Les paris sont IMMUABLES une fois créés.
"""

import sqlite3
import os
from datetime import datetime, date
from typing import Optional


DB_PATH = os.path.join(os.path.dirname(__file__), "..", "data", "predictions.db")


def get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db():
    """Crée toutes les tables si elles n'existent pas."""
    conn = get_connection()
    cursor = conn.cursor()

    cursor.executescript("""
        CREATE TABLE IF NOT EXISTS markets (
            id TEXT PRIMARY KEY,
            question TEXT NOT NULL,
            url TEXT,
            category TEXT,
            outcomes TEXT,  -- JSON array
            end_date TEXT,
            volume REAL,
            liquidity REAL,
            resolved INTEGER DEFAULT 0,
            resolved_outcome TEXT,
            resolved_price REAL,
            resolved_at TEXT,
            first_seen TEXT NOT NULL,
            last_updated TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS predictions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            market_id TEXT NOT NULL,
            run_date TEXT NOT NULL,
            bot_probability REAL NOT NULL,
            market_price REAL NOT NULL,
            chosen_outcome TEXT NOT NULL,
            edge REAL NOT NULL,
            confidence INTEGER NOT NULL,
            analysis TEXT,
            learning_memo TEXT,
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            FOREIGN KEY (market_id) REFERENCES markets(id)
        );

        CREATE TABLE IF NOT EXISTS bets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            prediction_id INTEGER NOT NULL,
            market_id TEXT NOT NULL,
            run_date TEXT NOT NULL,
            chosen_outcome TEXT NOT NULL,
            market_price_at_bet REAL NOT NULL,
            bot_probability REAL NOT NULL,
            confidence INTEGER NOT NULL,
            stake REAL NOT NULL DEFAULT 10.0,
            potential_gain REAL NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',  -- pending, won, lost
            result_pnl REAL,
            resolved_at TEXT,
            -- IMMUABLE : ces colonnes ne doivent JAMAIS être modifiées après INSERT
            locked_at TEXT NOT NULL DEFAULT (datetime('now')),
            FOREIGN KEY (prediction_id) REFERENCES predictions(id),
            FOREIGN KEY (market_id) REFERENCES markets(id)
        );

        CREATE TABLE IF NOT EXISTS daily_stats (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            run_date TEXT NOT NULL UNIQUE,
            total_bets_placed INTEGER DEFAULT 0,
            total_bets_resolved INTEGER DEFAULT 0,
            bets_won INTEGER DEFAULT 0,
            bets_lost INTEGER DEFAULT 0,
            daily_pnl REAL DEFAULT 0.0,
            bankroll_after REAL NOT NULL,
            brier_score REAL,
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS bankroll_resets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            reset_date TEXT NOT NULL,
            reason TEXT NOT NULL,
            analysis TEXT,
            bankroll_before REAL NOT NULL,
            bankroll_after REAL NOT NULL DEFAULT 500.0,
            total_bets_at_reset INTEGER,
            win_rate_at_reset REAL,
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS market_context (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            market_id TEXT NOT NULL,
            fetch_date TEXT NOT NULL,
            articles_summary TEXT NOT NULL,
            source TEXT NOT NULL,  -- 'GDELT', 'NewsAPI', 'Metaculus'
            article_count INTEGER DEFAULT 0,
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            FOREIGN KEY (market_id) REFERENCES markets(id)
        );

        CREATE INDEX IF NOT EXISTS idx_bets_status ON bets(status);
        CREATE INDEX IF NOT EXISTS idx_bets_market ON bets(market_id);
        CREATE INDEX IF NOT EXISTS idx_bets_run_date ON bets(run_date);
        CREATE INDEX IF NOT EXISTS idx_predictions_market ON predictions(market_id);
        CREATE INDEX IF NOT EXISTS idx_markets_resolved ON markets(resolved);
        CREATE INDEX IF NOT EXISTS idx_market_context_market ON market_context(market_id);
        CREATE INDEX IF NOT EXISTS idx_market_context_date ON market_context(fetch_date);
    """)

    conn.commit()
    conn.close()


# --- Markets ---

def upsert_market(market: dict):
    conn = get_connection()
    now = datetime.now().isoformat()
    conn.execute("""
        INSERT INTO markets (id, question, url, category, outcomes, end_date,
                             volume, liquidity, first_seen, last_updated)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            volume = excluded.volume,
            liquidity = excluded.liquidity,
            last_updated = excluded.last_updated
    """, (
        market["id"], market["question"], market["url"], market["category"],
        market["outcomes"], market["end_date"], market["volume"],
        market["liquidity"], now, now
    ))
    conn.commit()
    conn.close()


def get_unresolved_markets() -> list[dict]:
    conn = get_connection()
    rows = conn.execute(
        "SELECT * FROM markets WHERE resolved = 0"
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def mark_market_resolved(market_id: str, outcome: str, price: float):
    conn = get_connection()
    conn.execute("""
        UPDATE markets SET resolved = 1, resolved_outcome = ?,
        resolved_price = ?, resolved_at = ? WHERE id = ?
    """, (outcome, price, datetime.now().isoformat(), market_id))
    conn.commit()
    conn.close()


# --- Predictions ---

def save_prediction(prediction: dict) -> int:
    conn = get_connection()
    cursor = conn.execute("""
        INSERT INTO predictions (market_id, run_date, bot_probability,
            market_price, chosen_outcome, edge, confidence, analysis, learning_memo)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        prediction["market_id"], prediction["run_date"],
        prediction["bot_probability"], prediction["market_price"],
        prediction["chosen_outcome"], prediction["edge"],
        prediction["confidence"], prediction.get("analysis"),
        prediction.get("learning_memo")
    ))
    prediction_id = cursor.lastrowid
    conn.commit()
    conn.close()
    return prediction_id


# --- Bets (IMMUABLES) ---

def place_bet(bet: dict) -> int:
    """Place un pari. Une fois inséré, les colonnes de décision sont VERROUILLÉES."""
    conn = get_connection()
    potential_gain = bet["stake"] / bet["market_price_at_bet"] - bet["stake"]
    cursor = conn.execute("""
        INSERT INTO bets (prediction_id, market_id, run_date, chosen_outcome,
            market_price_at_bet, bot_probability, confidence, stake, potential_gain)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        bet["prediction_id"], bet["market_id"], bet["run_date"],
        bet["chosen_outcome"], bet["market_price_at_bet"],
        bet["bot_probability"], bet["confidence"], bet["stake"], potential_gain
    ))
    bet_id = cursor.lastrowid
    conn.commit()
    conn.close()
    return bet_id


def get_pending_bets() -> list[dict]:
    conn = get_connection()
    rows = conn.execute(
        "SELECT * FROM bets WHERE status = 'pending'"
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_pending_bets_count() -> int:
    conn = get_connection()
    row = conn.execute(
        "SELECT COUNT(*) as cnt FROM bets WHERE status = 'pending'"
    ).fetchone()
    conn.close()
    return row["cnt"]


def resolve_bet(bet_id: int, won: bool):
    """Résout un pari. Seuls le statut et le P&L sont modifiés (pas la décision)."""
    conn = get_connection()
    bet = conn.execute("SELECT * FROM bets WHERE id = ?", (bet_id,)).fetchone()
    if not bet:
        conn.close()
        return

    if won:
        pnl = bet["potential_gain"]
        status = "won"
    else:
        pnl = -bet["stake"]
        status = "lost"

    conn.execute("""
        UPDATE bets SET status = ?, result_pnl = ?, resolved_at = ?
        WHERE id = ?
    """, (status, pnl, datetime.now().isoformat(), bet_id))
    conn.commit()
    conn.close()


def has_existing_bet(market_id: str) -> bool:
    """Vérifie si un pari existe déjà pour ce marché (éviter les doublons)."""
    conn = get_connection()
    row = conn.execute(
        "SELECT COUNT(*) as cnt FROM bets WHERE market_id = ? AND status = 'pending'",
        (market_id,)
    ).fetchone()
    conn.close()
    return row["cnt"] > 0


# --- Bankroll ---

def get_current_bankroll() -> float:
    conn = get_connection()
    # Dernière valeur connue dans daily_stats
    row = conn.execute(
        "SELECT bankroll_after FROM daily_stats ORDER BY run_date DESC LIMIT 1"
    ).fetchone()
    if row:
        result = row["bankroll_after"]
    else:
        # Premier lancement : vérifier s'il y a eu un reset
        reset = conn.execute(
            "SELECT bankroll_after FROM bankroll_resets ORDER BY reset_date DESC LIMIT 1"
        ).fetchone()
        result = reset["bankroll_after"] if reset else 500.0
    conn.close()
    return result


def get_engaged_amount() -> float:
    """Montant total engagé dans les paris en cours."""
    conn = get_connection()
    row = conn.execute(
        "SELECT COALESCE(SUM(stake), 0) as total FROM bets WHERE status = 'pending'"
    ).fetchone()
    conn.close()
    return row["total"]


def save_daily_stats(stats: dict):
    conn = get_connection()
    conn.execute("""
        INSERT OR REPLACE INTO daily_stats (run_date, total_bets_placed,
            total_bets_resolved, bets_won, bets_lost, daily_pnl,
            bankroll_after, brier_score)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        stats["run_date"], stats["total_bets_placed"],
        stats["total_bets_resolved"], stats["bets_won"],
        stats["bets_lost"], stats["daily_pnl"],
        stats["bankroll_after"], stats.get("brier_score")
    ))
    conn.commit()
    conn.close()


def save_bankroll_reset(analysis: str, bankroll_before: float):
    conn = get_connection()
    # Statistiques au moment du reset
    total = conn.execute("SELECT COUNT(*) as c FROM bets WHERE status != 'pending'").fetchone()["c"]
    won = conn.execute("SELECT COUNT(*) as c FROM bets WHERE status = 'won'").fetchone()["c"]
    win_rate = (won / total * 100) if total > 0 else 0

    conn.execute("""
        INSERT INTO bankroll_resets (reset_date, reason, analysis,
            bankroll_before, total_bets_at_reset, win_rate_at_reset)
        VALUES (?, ?, ?, ?, ?, ?)
    """, (
        date.today().isoformat(), "Bankroll tombée à 0€", analysis,
        bankroll_before, total, win_rate
    ))
    conn.commit()
    conn.close()


# --- Stats pour rapports ---

def get_stats_period(start_date: str, end_date: str) -> dict:
    conn = get_connection()
    rows = conn.execute("""
        SELECT
            COUNT(*) as total,
            COALESCE(SUM(CASE WHEN status = 'won' THEN 1 ELSE 0 END), 0) as won,
            COALESCE(SUM(CASE WHEN status = 'lost' THEN 1 ELSE 0 END), 0) as lost,
            COALESCE(SUM(result_pnl), 0) as pnl,
            COALESCE(SUM(stake), 0) as total_staked
        FROM bets
        WHERE run_date BETWEEN ? AND ?
        AND status != 'pending'
    """, (start_date, end_date)).fetchone()
    conn.close()
    result = dict(rows)
    result["roi"] = (result["pnl"] / result["total_staked"] * 100) if result["total_staked"] > 0 else 0
    return result


def get_all_resolved_predictions() -> list[dict]:
    """Pour le calcul du Brier Score."""
    conn = get_connection()
    rows = conn.execute("""
        SELECT p.bot_probability, p.chosen_outcome, m.resolved_outcome
        FROM predictions p
        JOIN markets m ON p.market_id = m.id
        WHERE m.resolved = 1
    """).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_recent_errors(limit: int = 10) -> list[dict]:
    """Récupère les erreurs récentes pour l'auto-amélioration."""
    conn = get_connection()
    rows = conn.execute("""
        SELECT b.chosen_outcome, b.bot_probability, b.market_price_at_bet,
               b.confidence, b.result_pnl, m.question, m.resolved_outcome,
               p.analysis
        FROM bets b
        JOIN markets m ON b.market_id = m.id
        JOIN predictions p ON b.prediction_id = p.id
        WHERE b.status = 'lost'
        ORDER BY b.resolved_at DESC
        LIMIT ?
    """, (limit,)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def save_market_context(market_id: str, fetch_date: str,
                        articles_summary: str, source: str,
                        article_count: int):
    """Sauvegarde le contexte quotidien d'un marché."""
    conn = get_connection()
    conn.execute("""
        INSERT INTO market_context (market_id, fetch_date, articles_summary,
                                    source, article_count)
        VALUES (?, ?, ?, ?, ?)
    """, (market_id, fetch_date, articles_summary, source, article_count))
    conn.commit()
    conn.close()


def get_market_context(market_id: str, max_days: int = 7) -> list[dict]:
    """Récupère le contexte accumulé d'un marché sur les N derniers jours."""
    conn = get_connection()
    rows = conn.execute("""
        SELECT fetch_date, articles_summary, source, article_count
        FROM market_context
        WHERE market_id = ?
        ORDER BY fetch_date DESC
        LIMIT ?
    """, (market_id, max_days * 3)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_active_market_ids() -> list[str]:
    """Retourne les market_ids des paris en cours (pour l'enrichissement)."""
    conn = get_connection()
    rows = conn.execute("""
        SELECT DISTINCT b.market_id
        FROM bets b
        WHERE b.status = 'pending'
    """).fetchall()
    conn.close()
    return [r["market_id"] for r in rows]


def get_market_by_id(market_id: str) -> Optional[dict]:
    """Récupère un marché par son ID."""
    conn = get_connection()
    row = conn.execute("SELECT * FROM markets WHERE id = ?", (market_id,)).fetchone()
    conn.close()
    return dict(row) if row else None


def get_today_new_bets() -> list[dict]:
    conn = get_connection()
    today = date.today().isoformat()
    rows = conn.execute("""
        SELECT b.*, m.question, m.url
        FROM bets b
        JOIN markets m ON b.market_id = m.id
        WHERE b.run_date = ?
    """, (today,)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_today_resolutions() -> list[dict]:
    conn = get_connection()
    today = date.today().isoformat()
    rows = conn.execute("""
        SELECT b.*, m.question, m.url
        FROM bets b
        JOIN markets m ON b.market_id = m.id
        WHERE date(b.resolved_at) = ?
    """, (today,)).fetchall()
    conn.close()
    return [dict(r) for r in rows]
