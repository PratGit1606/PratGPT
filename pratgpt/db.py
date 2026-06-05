import sqlite3
from datetime import datetime
from pratgpt.config import DB_PATH


def get_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db():
    conn = get_connection()

    conn.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            telegram_username TEXT UNIQUE,
            telegram_chat_id INTEGER,
            name TEXT DEFAULT '',
            institution TEXT DEFAULT '',
            research_summary TEXT DEFAULT '',
            primary_mode TEXT DEFAULT 'phd',
            profile_text TEXT DEFAULT '',
            onboarded BOOLEAN DEFAULT 0,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS outreach (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT,
            name TEXT,
            university_or_company TEXT DEFAULT '',
            mode TEXT,
            email_address TEXT DEFAULT '',
            linkedin_url TEXT DEFAULT '',
            date_sent DATETIME,
            status TEXT DEFAULT 'sent',
            draft_used TEXT DEFAULT '',
            notes TEXT DEFAULT ''
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS phd_apps (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT,
            university TEXT,
            type TEXT,
            deadline DATE,
            sop_done BOOLEAN DEFAULT 0,
            sop_tailored BOOLEAN DEFAULT 0,
            sop_draft TEXT,
            lor_requested BOOLEAN DEFAULT 0,
            lor_submitted INTEGER DEFAULT 0,
            transcript_sent BOOLEAN DEFAULT 0,
            application_submitted BOOLEAN DEFAULT 0,
            professor_contacted BOOLEAN DEFAULT 0,
            professor_responded BOOLEAN DEFAULT 0,
            notes TEXT
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS content (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT,
            draft TEXT,
            hashtags TEXT,
            source_type TEXT,
            source_url TEXT,
            style TEXT,
            scheduled_time DATETIME,
            delivered BOOLEAN DEFAULT 0,
            skipped BOOLEAN DEFAULT 0,
            posted BOOLEAN DEFAULT 0
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT,
            date DATE,
            amount REAL,
            category TEXT,
            description TEXT,
            source TEXT,
            created_at DATETIME
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS budget_config (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT,
            weekly_limit REAL,
            monthly_limit REAL,
            plaid_access_token TEXT,
            alert_threshold REAL DEFAULT 0.8
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT,
            source_minion TEXT,
            event_type TEXT,
            payload TEXT,
            created_at DATETIME,
            processed BOOLEAN DEFAULT 0
        )
    """)

    conn.commit()
    conn.close()


# --- Users ---

def get_user(username: str):
    conn = get_connection()
    row = conn.execute("SELECT * FROM users WHERE telegram_username = ?", (username,)).fetchone()
    conn.close()
    return dict(row) if row else None


def create_user(username: str):
    conn = get_connection()
    conn.execute("INSERT OR IGNORE INTO users (telegram_username) VALUES (?)", (username,))
    conn.commit()
    conn.close()


def create_user_full(username, name, institution, research_summary, primary_mode, profile_text, onboarded=False):
    conn = get_connection()
    conn.execute("""
        INSERT OR IGNORE INTO users
        (telegram_username, name, institution, research_summary, primary_mode, profile_text, onboarded)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    """, (username, name, institution, research_summary, primary_mode, profile_text, int(onboarded)))
    conn.commit()
    conn.close()


def update_user_onboarding(username, name, institution, research_summary, primary_mode, profile_text):
    conn = get_connection()
    conn.execute("""
        UPDATE users SET name=?, institution=?, research_summary=?, primary_mode=?, profile_text=?, onboarded=1
        WHERE telegram_username=?
    """, (name, institution, research_summary, primary_mode, profile_text, username))
    conn.commit()
    conn.close()


def update_user_profile(username, profile_text):
    conn = get_connection()
    conn.execute("UPDATE users SET profile_text=? WHERE telegram_username=?", (profile_text, username))
    conn.commit()
    conn.close()


def update_chat_id(username, chat_id):
    conn = get_connection()
    conn.execute("UPDATE users SET telegram_chat_id=? WHERE telegram_username=?", (chat_id, username))
    conn.commit()
    conn.close()


# --- Outreach ---

def log_outreach(user_id, name, university_or_company, mode, email_address, linkedin_url, status, draft_used, notes=""):
    conn = get_connection()
    conn.execute("""
        INSERT INTO outreach (user_id, name, university_or_company, mode, email_address, linkedin_url, date_sent, status, draft_used, notes)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (user_id, name, university_or_company, mode, email_address, linkedin_url, datetime.now().isoformat(), status, draft_used, notes))
    conn.commit()
    conn.close()


def get_outreach_log(user_id):
    conn = get_connection()
    rows = conn.execute(
        "SELECT * FROM outreach WHERE user_id=? ORDER BY date_sent DESC", (user_id,)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_pending_outreach(user_id):
    conn = get_connection()
    rows = conn.execute(
        "SELECT * FROM outreach WHERE user_id=? AND status='sent' ORDER BY date_sent DESC", (user_id,)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_outreach_stats(user_id):
    conn = get_connection()
    total = conn.execute("SELECT COUNT(*) FROM outreach WHERE user_id=?", (user_id,)).fetchone()[0]
    sent = conn.execute("SELECT COUNT(*) FROM outreach WHERE user_id=? AND status='sent'", (user_id,)).fetchone()[0]
    replied = conn.execute("SELECT COUNT(*) FROM outreach WHERE user_id=? AND status='replied'", (user_id,)).fetchone()[0]
    no_response = conn.execute("SELECT COUNT(*) FROM outreach WHERE user_id=? AND status='no_response'", (user_id,)).fetchone()[0]
    conn.close()
    return {"total": total, "sent": sent, "replied": replied, "no_response": no_response}


# --- PhD Apps ---

def add_phd_app(user_id, university, app_type, deadline):
    conn = get_connection()
    conn.execute(
        "INSERT INTO phd_apps (user_id, university, type, deadline) VALUES (?, ?, ?, ?)",
        (user_id, university, app_type, deadline),
    )
    conn.commit()
    conn.close()


def get_phd_apps(user_id):
    conn = get_connection()
    rows = conn.execute(
        "SELECT * FROM phd_apps WHERE user_id=? ORDER BY deadline ASC", (user_id,)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_phd_app_by_university(user_id, university):
    conn = get_connection()
    row = conn.execute(
        "SELECT * FROM phd_apps WHERE user_id=? AND university LIKE ?",
        (user_id, f"%{university}%"),
    ).fetchone()
    conn.close()
    return dict(row) if row else None


def update_phd_app_field(app_id, field, value):
    allowed = {
        "sop_done", "sop_tailored", "sop_draft", "lor_requested",
        "lor_submitted", "transcript_sent", "application_submitted",
        "professor_contacted", "professor_responded", "notes",
        "deadline", "type", "university",
    }
    if field not in allowed:
        return False
    conn = get_connection()
    conn.execute(f"UPDATE phd_apps SET {field}=? WHERE id=?", (value, app_id))
    conn.commit()
    conn.close()
    return True


def delete_phd_app(user_id, university):
    conn = get_connection()
    cursor = conn.execute(
        "DELETE FROM phd_apps WHERE user_id=? AND university LIKE ?",
        (user_id, f"%{university}%"),
    )
    conn.commit()
    deleted = cursor.rowcount > 0
    conn.close()
    return deleted


def set_professor_contacted_by_university(user_id, university):
    conn = get_connection()
    cursor = conn.execute(
        "UPDATE phd_apps SET professor_contacted=1 WHERE user_id=? AND (university LIKE ? OR ? LIKE '%' || university || '%')",
        (user_id, f"%{university}%", university),
    )
    conn.commit()
    updated = cursor.rowcount > 0
    conn.close()
    return updated


def set_professor_responded_by_university(user_id, university):
    conn = get_connection()
    cursor = conn.execute(
        "UPDATE phd_apps SET professor_responded=1 WHERE user_id=? AND (university LIKE ? OR ? LIKE '%' || university || '%')",
        (user_id, f"%{university}%", university),
    )
    conn.commit()
    updated = cursor.rowcount > 0
    conn.close()
    return updated


def find_university_from_outreach(user_id, name):
    conn = get_connection()
    row = conn.execute(
        "SELECT university_or_company FROM outreach WHERE user_id=? AND name LIKE ? AND university_or_company != '' ORDER BY date_sent DESC LIMIT 1",
        (user_id, f"%{name}%"),
    ).fetchone()
    conn.close()
    return row[0] if row else ""


def update_outreach_status_by_name(user_id, name, status):
    conn = get_connection()
    cursor = conn.execute(
        "UPDATE outreach SET status=? WHERE user_id=? AND name=? AND status != ?",
        (status, user_id, name, status),
    )
    conn.commit()
    updated = cursor.rowcount > 0
    conn.close()
    return updated
