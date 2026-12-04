import sqlite3
from pathlib import Path
from datetime import datetime
import pandas as pd

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "qorgau_database.db"


def get_connection():
    return sqlite3.connect(DB_PATH)


def init_database():
    """Оқиғалар және бейне есептері кестелерін дайындау."""
    with get_connection() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                event_type TEXT NOT NULL,
                description TEXT,
                status TEXT DEFAULT 'Күтуде'
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS video_reports (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                filename TEXT NOT NULL,
                frame_count INTEGER,
                fps REAL,
                duration REAL,
                width INTEGER,
                height INTEGER,
                teacher_note TEXT,
                review_status TEXT DEFAULT 'Қолмен тексеру қажет'
            )
        """)


# ОҚИҒАЛАР ЖУРНАЛЫ

def save_event(event_type, description):
    with get_connection() as conn:
        conn.execute("""
            INSERT INTO events (created_at, event_type, description, status)
            VALUES (?, ?, ?, ?)
        """, (
            datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            event_type, description, "Күтуде"
        ))


def get_events():
    with get_connection() as conn:
        return pd.read_sql_query(
            "SELECT * FROM events ORDER BY id DESC", conn
        )


def update_event_status(event_id, status):
    with get_connection() as conn:
        conn.execute("""
            UPDATE events SET status = ? WHERE id = ?
        """, (status, event_id))


def update_event_review(event_id, status, description):
    with get_connection() as conn:
        conn.execute("""
            UPDATE events SET status = ?, description = ? WHERE id = ?
        """, (status, description, event_id))


# БЕЙНЕ ЕСЕПТЕРІ

def save_video_report(metadata, teacher_note=""):
    """Бейненің техникалық мәліметтері мен мұғалім жазбасын сақтау."""
    if not metadata or metadata.get("status") != "success":
        return None

    with get_connection() as conn:
        cursor = conn.execute("""
            INSERT INTO video_reports (
                created_at, filename, frame_count, fps, duration,
                width, height, teacher_note, review_status
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            metadata.get("filename", "Белгісіз файл"),
            metadata.get("frame_count", 0),
            metadata.get("fps", 0),
            metadata.get("duration", 0),
            metadata.get("width", 0),
            metadata.get("height", 0),
            teacher_note,
            "Қолмен тексеру қажет"
        ))
        return cursor.lastrowid


def get_video_reports():
    """Сақталған бейне есептерін жаңадан ескісіне қарай алу."""
    with get_connection() as conn:
        return pd.read_sql_query("""
            SELECT id, created_at, filename, frame_count, fps,
                   duration, width, height, teacher_note, review_status
            FROM video_reports
            ORDER BY id DESC
        """, conn)


def get_video_report_by_id(report_id):
    """Бейне есебін ID бойынша алу."""
    with get_connection() as conn:
        return pd.read_sql_query("""
            SELECT *
            FROM video_reports
            WHERE id = ?
        """, conn, params=(report_id,))
