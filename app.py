import sqlite3
import shutil
import subprocess
import os
import json
import queue
import threading
import time
from pathlib import Path
from datetime import datetime

import pandas as pd
import streamlit as st

from analytics_utils import calculate_statistics
from theme import apply_theme, page_header, top_nav, footer
from demo_data import DEMO_ZONE_VALUES
from visualization import render_zone_grid, render_zone_chart, render_demo_kpi
from video_analysis import analyze_video_metadata
from video_reports import create_video_report, export_video_report
from database import (
    init_database as init_journal_database,
    save_event as save_journal_event,
    get_events as get_journal_events,
    update_event_review as update_journal_review,
    save_video_report,
    get_video_reports,
    get_video_report_by_id,
)



def get_app_secret(name: str, default: str = "") -> str:
    """Read a secret from environment variables or Streamlit Cloud Secrets."""
    value = os.environ.get(name, "")
    if value:
        return str(value).strip()
    try:
        value = st.secrets.get(name, default)
        return str(value).strip() if value is not None else default
    except Exception:
        return default

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "qorgau_database.db"
CLIP_DIR = BASE_DIR / "qorgau_data" / "clips"
CLIP_DIR.mkdir(parents=True, exist_ok=True)


# -------------------- Telegram notifications --------------------
def send_telegram_notification(title: str, body: str, clip_id: int = None):
    """Telegram Bot API арқылы мұғалімнің чатына бейтарап хабарлама жібереді."""
    import urllib.parse
    import urllib.request
    import urllib.error

    bot_token = get_app_secret("QORGAU_TELEGRAM_BOT_TOKEN")
    chat_id = get_app_secret("QORGAU_TELEGRAM_CHAT_ID")

    if not bot_token or not chat_id:
        return False, (
            "Telegram бапталмаған. QORGAU_TELEGRAM_BOT_TOKEN және "
            "QORGAU_TELEGRAM_CHAT_ID айнымалыларын орнатыңыз."
        )

    message_text = f"{title}\n{body}"
    if clip_id is not None:
        message_text += f"\nТексеру ID: {clip_id}"

    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    payload = urllib.parse.urlencode({
        "chat_id": chat_id,
        "text": message_text,
        "disable_web_page_preview": "true",
    }).encode("utf-8")

    request = urllib.request.Request(url, data=payload, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=12) as response:
            result = json.loads(response.read().decode("utf-8"))
        if result.get("ok"):
            return True, "Telegram хабарламасы сәтті жіберілді."
        return False, f"Telegram API қатесі: {result.get('description', 'Белгісіз қате')}"
    except urllib.error.HTTPError as error:
        try:
            detail = error.read().decode("utf-8")
        except Exception:
            detail = str(error)
        return False, f"Telegram HTTP қатесі ({error.code}): {detail[:250]}"
    except Exception as error:
        return False, f"Telegram-ға қосылу қатесі: {error}"



def send_telegram_photo(photo_bytes: bytes, caption: str, bot_token: str = "", chat_id: str = ""):
    """Скриншотты Telegram-ға multipart/form-data арқылы жібереді."""
    import urllib.request
    import uuid

    bot_token = (bot_token or get_app_secret("QORGAU_TELEGRAM_BOT_TOKEN")).strip()
    chat_id = (chat_id or get_app_secret("QORGAU_TELEGRAM_CHAT_ID")).strip()
    if not bot_token or not chat_id:
        return False, "Telegram Bot Token немесе Chat ID орнатылмаған."

    boundary = "----QorgauBoundary" + uuid.uuid4().hex
    chunks = [
        f"--{boundary}\r\n".encode("utf-8"),
        b'Content-Disposition: form-data; name="chat_id"\r\n\r\n',
        chat_id.encode("utf-8"),
        b"\r\n",
        f"--{boundary}\r\n".encode("utf-8"),
        b'Content-Disposition: form-data; name="caption"\r\n\r\n',
        caption[:900].encode("utf-8"),
        b"\r\n",
        f"--{boundary}\r\n".encode("utf-8"),
        b'Content-Disposition: form-data; name="photo"; filename="qorgau_alert.jpg"\r\n',
        b"Content-Type: image/jpeg\r\n\r\n",
        photo_bytes,
        b"\r\n",
        f"--{boundary}--\r\n".encode("utf-8"),
    ]
    request = urllib.request.Request(
        f"https://api.telegram.org/bot{bot_token}/sendPhoto",
        data=b"".join(chunks),
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            result = json.loads(response.read().decode("utf-8"))
        if result.get("ok"):
            return True, "LIVE камера скриншоты Telegram-ға жіберілді."
        return False, f"Telegram API қатесі: {result.get('description', 'Белгісіз қате')}"
    except Exception as error:
        return False, f"Telegram скриншот жіберу қатесі: {error}"


_TELEGRAM_ALERT_QUEUE = None
_TELEGRAM_ALERT_RESULTS = None

def _telegram_alert_worker(alert_queue, result_queue):
    """Әр Streamlit rerun үшін жеке кезек тұтынушысы; құпиялар worker-ге дайын беріледі."""
    while True:
        photo_bytes, caption, bot_token, chat_id = alert_queue.get()
        try:
            ok, message = send_telegram_photo(
                photo_bytes, caption, bot_token=bot_token, chat_id=chat_id
            )
            try:
                result_queue.put_nowait((ok, message))
            except queue.Full:
                pass
        finally:
            alert_queue.task_done()

@st.cache_resource(show_spinner=False)
def _get_telegram_alert_system():
    """Кезек пен worker ағыны бір рет қана жасалады (әр rerun сайын емес)."""
    alert_queue = queue.Queue(maxsize=3)
    result_queue = queue.Queue(maxsize=10)
    threading.Thread(
        target=_telegram_alert_worker,
        args=(alert_queue, result_queue),
        name="nazar-telegram-alerts",
        daemon=True,
    ).start()
    return alert_queue, result_queue



def notify_new_clip(clip_id: int, clip_name: str, clip_path=None):
    """Жаңа демо-клип туралы мәтін және клиптің кадр-скриншотын Telegram-ға жібереді."""
    title = "NAZAR — жаңа үзінді"
    body = f"«{Path(clip_name).stem[:45]}» тексеру клипі мұғалім қарауына дайын."
    text_ok, text_result = send_telegram_notification(title, body, clip_id)

    photo_ok = False
    photo_result = "Клип кадры жіберілмеді."
    if clip_path:
        try:
            import cv2
            capture = cv2.VideoCapture(str(clip_path))
            if not capture.isOpened():
                raise RuntimeError("Клип файлын OpenCV аша алмады.")
            frame_count = int(capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
            if frame_count > 0:
                capture.set(cv2.CAP_PROP_POS_FRAMES, max(0, frame_count // 2))
            ok, frame = capture.read()
            if not ok:
                capture.set(cv2.CAP_PROP_POS_FRAMES, 0)
                ok, frame = capture.read()
            capture.release()
            if not ok:
                raise RuntimeError("Клиптен скриншот кадрын алу мүмкін болмады.")
            encoded_ok, encoded = cv2.imencode(
                ".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 82]
            )
            if not encoded_ok:
                raise RuntimeError("Кадрды JPEG форматына айналдыру мүмкін болмады.")
            photo_ok, photo_result = send_telegram_photo(
                encoded.tobytes(),
                f"NAZAR — тексеру клипінің кадры. ID: {clip_id}. "
                "Бұл кадр автоматты қорытынды емес, мұғалімнің қарауына арналған."
            )
        except Exception as error:
            photo_result = f"Клип скриншот қатесі: {error}"

    return (text_ok and photo_ok), f"{text_result} {photo_result}"


try:
    from PIL import Image
    _PAGE_ICON = Image.open(BASE_DIR / "assets" / "logo.png")
except Exception:
    _PAGE_ICON = "🛡️"

st.set_page_config(
    page_title="NAZAR",
    page_icon=_PAGE_ICON,
    layout="wide",
    initial_sidebar_state="collapsed",
)

init_journal_database()

# Telegram кезегі мен worker (set_page_config-тен кейін, бір рет)
_TELEGRAM_ALERT_QUEUE, _TELEGRAM_ALERT_RESULTS = _get_telegram_alert_system()

# LIVE камерадан Telegram-ға жіберу нәтижесін интерфейсте көрсету
while not _TELEGRAM_ALERT_RESULTS.empty():
    try:
        _sent, _message = _TELEGRAM_ALERT_RESULTS.get_nowait()
        if _sent:
            st.success(_message)
        else:
            st.error(_message)
    except queue.Empty:
        break


# Keep the existing SQLite database and add the Colab review table if needed.
with sqlite3.connect(DB_PATH) as conn:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS pedagog_reviews (
            id TEXT PRIMARY KEY,
            clip_name TEXT,
            teacher_note TEXT,
            review_status TEXT,
            saved_at TEXT
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS clip_reviews (
            clip_id INTEGER PRIMARY KEY AUTOINCREMENT,
            clip_name TEXT NOT NULL,
            clip_path TEXT NOT NULL,
            teacher_note TEXT DEFAULT '',
            review_status TEXT DEFAULT 'Қаралмады',
            saved_at TEXT NOT NULL
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS visual_analysis_runs (
            run_id INTEGER PRIMARY KEY AUTOINCREMENT,
            source_name TEXT NOT NULL,
            created_at TEXT NOT NULL,
            fps REAL,
            frame_count INTEGER,
            duration REAL,
            threshold REAL,
            exceed_count INTEGER,
            interval_count INTEGER
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS visual_analysis_intervals (
            interval_id INTEGER PRIMARY KEY AUTOINCREMENT,
            run_id INTEGER NOT NULL,
            clip_id INTEGER,
            clip_name TEXT NOT NULL,
            start_sec REAL,
            end_sec REAL,
            change_frames INTEGER,
            FOREIGN KEY(run_id) REFERENCES visual_analysis_runs(run_id)
        )
    """)

apply_theme()


def get_pedagog_reviews():
    with sqlite3.connect(DB_PATH) as conn:
        return pd.read_sql_query(
            "SELECT * FROM pedagog_reviews ORDER BY saved_at DESC",
            conn,
        )


def get_saved_clips():
    with sqlite3.connect(DB_PATH) as conn:
        return pd.read_sql_query(
            "SELECT * FROM clip_reviews ORDER BY clip_id DESC",
            conn,
        )


def get_browser_compatible_video(clip_path: Path, clip_id: int):
    """
    Браузерде ойнатуға арналған H.264 MP4 preview жасайды.
    Түпнұсқа клип өзгертілмейді және жүктеу үшін сол күйі сақталады.
    """
    preview_dir = BASE_DIR / "qorgau_data" / "previews"
    preview_dir.mkdir(parents=True, exist_ok=True)
    preview_path = preview_dir / f"clip_{clip_id}_preview.mp4"

    # Дайын preview бар және түпнұсқадан жаңарақ болса, қайта кодтамаймыз.
    if preview_path.exists() and preview_path.stat().st_mtime >= clip_path.stat().st_mtime:
        return preview_path, None

    ffmpeg_exe = shutil.which("ffmpeg")
    if not ffmpeg_exe:
        try:
            import imageio_ffmpeg
            ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()
        except ImportError:
            return None, (
                "Бұл бейненің кодегін браузер қолдамауы мүмкін. "
                "Ішінен көру үшін терминалда `pip install imageio-ffmpeg` "
                "командасын бір рет орындап, жүйені қайта іске қосыңыз."
            )

    command = [
        ffmpeg_exe, "-y", "-i", str(clip_path),
        "-map", "0:v:0", "-map", "0:a?",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
        "-pix_fmt", "yuv420p", "-movflags", "+faststart",
        "-c:a", "aac", "-b:a", "128k",
        str(preview_path),
    ]
    try:
        result = subprocess.run(
            command, capture_output=True, text=True, timeout=600
        )
        if result.returncode == 0 and preview_path.exists() and preview_path.stat().st_size:
            return preview_path, None
        preview_path.unlink(missing_ok=True)
        details = (result.stderr or "FFmpeg қатесі")[-700:]
        return None, f"Бейнені браузер форматына түрлендіру сәтсіз аяқталды: {details}"
    except subprocess.TimeoutExpired:
        preview_path.unlink(missing_ok=True)
        return None, "Бейне ұзақ өңделді. Қысқарақ файлмен қайта көріңіз."
    except Exception as error:
        preview_path.unlink(missing_ok=True)
        return None, f"Бейне preview дайындау қатесі: {error}"


def save_uploaded_clip(uploaded_file):
    """Сақталған демо-клипті дискіге және оның деректерін SQLite-қа жазады."""
    import uuid

    suffix = Path(uploaded_file.name).suffix.lower()
    if suffix not in {".mp4", ".mov", ".avi"}:
        raise ValueError("Тек MP4, MOV немесе AVI файлдарын жүктеуге болады.")

    safe_name = Path(uploaded_file.name).name
    unique_name = f"{uuid.uuid4().hex[:10]}_{safe_name}"
    clip_path = CLIP_DIR / unique_name

    clip_path.write_bytes(uploaded_file.getvalue())

    with sqlite3.connect(DB_PATH) as conn:
        cursor = conn.execute(
            """
            INSERT INTO clip_reviews
                (clip_name, clip_path, teacher_note, review_status, saved_at)
            VALUES (?, ?, '', 'Қаралмады', ?)
            """,
            (
                safe_name,
                str(clip_path.relative_to(BASE_DIR)),
                datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            ),
        )
        clip_id = int(cursor.lastrowid)

    try:
        notify_new_clip(clip_id, safe_name, clip_path)
    except Exception:
        pass
    return clip_id


def update_saved_clip_review(clip_id, teacher_note, review_status):
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            """
            UPDATE clip_reviews
            SET teacher_note = ?, review_status = ?
            WHERE clip_id = ?
            """,
            (teacher_note, review_status, clip_id),
        )



def save_generated_clip_bytes(clip_name, clip_bytes):
    """Автоматты жасалған бейне үзіндісін файлға және SQLite базасына сақтайды."""
    import uuid

    safe_name = Path(clip_name).name
    unique_name = f"{uuid.uuid4().hex[:10]}_{safe_name}"
    clip_path = CLIP_DIR / unique_name
    clip_path.write_bytes(clip_bytes)

    with sqlite3.connect(DB_PATH) as conn:
        cursor = conn.execute(
            """
            INSERT INTO clip_reviews
                (clip_name, clip_path, teacher_note, review_status, saved_at)
            VALUES (?, ?, '', 'Қаралмады', ?)
            """,
            (
                safe_name,
                str(clip_path.relative_to(BASE_DIR)),
                datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            ),
        )
        clip_id = int(cursor.lastrowid)

    # Telegram мұғалімге клип туралы мәтін және клиптің бір кадрын жібереді.
    # Бұл нақты қауіптің немесе буллингтің расталғанын білдірмейді.
    try:
        notify_new_clip(clip_id, safe_name, clip_path)
    except Exception:
        pass
    return clip_id


def save_visual_analysis_record(source_name, result, saved_clips):
    """Сақталған автоматты визуал талдау нәтижесі мен уақыт аралықтарын базаға жазады."""
    created_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with sqlite3.connect(DB_PATH) as conn:
        cursor = conn.execute(
            """
            INSERT INTO visual_analysis_runs
                (source_name, created_at, fps, frame_count, duration,
                 threshold, exceed_count, interval_count)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                source_name, created_at, result["fps"], result["frame_count"],
                result["duration"], result["threshold"], result["exceed_count"],
                result["interval_count"]
            ),
        )
        run_id = int(cursor.lastrowid)
        for item in saved_clips:
            conn.execute(
                """
                INSERT INTO visual_analysis_intervals
                    (run_id, clip_id, clip_name, start_sec, end_sec, change_frames)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    run_id, item["clip_id"], item["name"], item["start"],
                    item["end"], item["frames"]
                ),
            )
        return run_id


def get_visual_analysis_runs():
    with sqlite3.connect(DB_PATH) as conn:
        return pd.read_sql_query(
            "SELECT * FROM visual_analysis_runs ORDER BY run_id DESC", conn
        )


def get_visual_analysis_intervals(run_id):
    with sqlite3.connect(DB_PATH) as conn:
        return pd.read_sql_query(
            """
            SELECT i.*, c.clip_path, c.review_status, c.teacher_note
            FROM visual_analysis_intervals i
            LEFT JOIN clip_reviews c ON c.clip_id = i.clip_id
            WHERE i.run_id = ?
            ORDER BY i.interval_id
            """,
            conn,
            params=(run_id,),
        )


def analyze_video_for_visual_changes(video_bytes, original_name):
    """
    Бейне кадрлары арасындағы жалпы визуал өзгерісті есептейді.
    Бұл әрекет, тұлға немесе буллинг классификаторы емес.
    Нәтиже: статистика және мұғалім қарауына ұсынылатын қысқа клиптер.
    """
    import cv2
    import numpy as np
    import tempfile

    with tempfile.TemporaryDirectory() as temp_dir:
        source_path = Path(temp_dir) / Path(original_name).name
        source_path.write_bytes(video_bytes)

        cap = cv2.VideoCapture(str(source_path))
        if not cap.isOpened():
            raise ValueError("Бейне ашылмады. MP4, MOV немесе AVI файлын тексеріңіз.")

        fps = cap.get(cv2.CAP_PROP_FPS)
        if not fps or not np.isfinite(fps) or fps <= 0:
            fps = 25.0

        scores = []
        previous = None
        decoded_frames = 0

        while True:
            ok, frame = cap.read()
            if not ok:
                break
            decoded_frames += 1
            height, width = frame.shape[:2]
            scale = min(1.0, 320 / max(height, width))
            small = cv2.resize(
                frame,
                (max(1, int(width * scale)), max(1, int(height * scale))),
            )
            gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
            gray = cv2.GaussianBlur(gray, (5, 5), 0)
            if previous is not None:
                scores.append(float(np.mean(cv2.absdiff(gray, previous))))
            previous = gray
        cap.release()

        duration = decoded_frames / fps if fps > 0 else 0
        if len(scores) < 3:
            raise ValueError("Талдауға жеткілікті кадр табылмады.")

        window = max(1, int(fps * 0.25))
        smooth = np.convolve(
            np.asarray(scores), np.ones(window) / window, mode="same"
        )

        median = float(np.median(smooth))
        mad = float(np.median(np.abs(smooth - median)))
        threshold = median + max(3.0 * mad, 0.5)
        exceed_indices = np.flatnonzero(smooth > threshold)

        merge_gap_frames = max(1, int(round(0.75 * fps)))
        groups = []
        for frame_idx in exceed_indices:
            if not groups or frame_idx - groups[-1][-1] > merge_gap_frames:
                groups.append([int(frame_idx)])
            else:
                groups[-1].append(int(frame_idx))

        intervals = []
        for group in groups:
            event_start = (group[0] + 1) / fps
            event_end = (group[-1] + 2) / fps
            start = max(0.0, event_start - 3.0)
            end = min(duration, event_end + 2.0)
            if end > start:
                intervals.append((start, end, len(group)))

        generated = []
        for number, (start, end, count) in enumerate(intervals, start=1):
            cap = cv2.VideoCapture(str(source_path))
            cap.set(cv2.CAP_PROP_POS_MSEC, start * 1000)
            output_path = Path(temp_dir) / f"review_{number:02d}.mp4"
            writer = None
            target_frames = max(1, int(round((end - start) * fps)))
            written = 0

            while written < target_frames:
                ok, frame = cap.read()
                if not ok:
                    break
                if writer is None:
                    h, w = frame.shape[:2]
                    writer = cv2.VideoWriter(
                        str(output_path),
                        cv2.VideoWriter_fourcc(*"mp4v"),
                        fps,
                        (w, h),
                    )
                writer.write(frame)
                written += 1

            cap.release()
            if writer is not None:
                writer.release()

            if output_path.exists() and output_path.stat().st_size > 0:
                generated.append({
                    "name": f"{Path(original_name).stem}_review_{number:02d}.mp4",
                    "bytes": output_path.read_bytes(),
                    "start": round(start, 2),
                    "end": round(end, 2),
                    "frames": count,
                })

        return {
            "fps": round(float(fps), 2),
            "frame_count": decoded_frames,
            "duration": round(float(duration), 2),
            "median": round(median, 3),
            "threshold": round(float(threshold), 3),
            "exceed_count": int(len(exceed_indices)),
            "interval_count": len(intervals),
            "clips": generated,
        }

def get_event_counts():
    events = get_journal_events()
    if events.empty:
        return 0, 0, 0, events
    pending = int((events["status"] == "Күтуде").sum())
    reviewed = int((events["status"] == "Қаралды").sum())
    follow_up = int((events["status"] == "Қосымша бақылау").sum())
    return pending, reviewed, follow_up, events




def extract_demo_frames_for_ai(video_path: Path, sample_count: int = 5):
    """Демо-клиптен бірнеше кадрды алып, көру моделіне жіберуге дайындайды."""
    import base64
    import cv2

    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise ValueError("Бейнеүзіндіні ашу мүмкін болмады.")

    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    if total < 1:
        cap.release()
        raise ValueError("Бейнеүзіндіден кадр оқылмады.")

    indexes = sorted(set(
        int(x) for x in __import__("numpy").linspace(
            0, max(0, total - 1), min(sample_count, total)
        )
    ))
    frames = []
    for index in indexes:
        cap.set(cv2.CAP_PROP_POS_FRAMES, index)
        ok, frame = cap.read()
        if not ok:
            continue
        height, width = frame.shape[:2]
        scale = min(1.0, 768 / max(height, width))
        if scale < 1.0:
            frame = cv2.resize(
                frame,
                (max(1, int(width * scale)), max(1, int(height * scale))),
            )
        ok, encoded = cv2.imencode(
            ".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 82]
        )
        if ok:
            payload = base64.b64encode(encoded.tobytes()).decode("ascii")
            frames.append("data:image/jpeg;base64," + payload)

    cap.release()
    if not frames:
        raise ValueError("AI талдауы үшін кадр дайындау мүмкін болмады.")
    return frames


def analyze_demo_clip_with_vision_ai(video_path: Path):
    """Тек келісілген, жеке тұлғаны анықтамайтын демо-клип кадрларын AI-ға береді."""
    import os
    from openai import OpenAI

    api_key = get_app_secret("OPENAI_API_KEY")
    if not api_key:
        raise RuntimeError(
            "OPENAI_API_KEY табылмады. API кілтін Windows орта айнымалысына орнатыңыз."
        )

    frame_urls = extract_demo_frames_for_ai(video_path, sample_count=5)
    content = [{
        "type": "input_text",
        "text": (
            "Сен мектеп қауіпсіздігіне арналған NAZAR жүйесінің демонстрациялық "
            "видео талдаушысысың. Төмендегі кадрлар бір қысқа видеоүзіндіден алынған. "
            "Қазақ тілінде қарапайым мұғалімге арналған қысқа түсіндірме бер. "
            "Тек көзге анық көрінетін әрекеттерді сипатта: мысалы, зат лақтыруға, "
            "итеруге, құлауға немесе топ болып қоршауға ұқсас көрініс. Кадрлардан "
            "көрінбейтін оқиғаны ойдан қоспа. Ниетті, кінәні, буллингтің болғанын "
            "немесе кімнің жәбірленуші екенін кесімді түрде анықтама. Егер көрініс "
            "анық болмаса, соны ашық айт. Қалыпты ойын/қозғалысты автоматты түрде "
            "қауіпті деп атама. Жауап құрылымы: "
            "1) «Не байқалды?» — 1-2 сөйлем; "
            "2) «Неліктен мұғалім қарауы керек?» — бір сөйлем; "
            "3) «Ұсыныс» — мұғалімге бейтарап тексеру қадамы. "
            "Қауіп расталды деп жазба; бұл тек алдын ала байқау."
        ),
    }]
    for url in frame_urls:
        content.append({
            "type": "input_image",
            "image_url": url,
            "detail": "high",
        })

    client = OpenAI(api_key=api_key)
    response = client.responses.create(
        model=os.environ.get("OPENAI_VISION_MODEL", "gpt-4.1"),
        input=[{"role": "user", "content": content}],
        max_output_tokens=350,
    )
    return response.output_text


# -------------------- Sidebar --------------------
NAV_PAGES = [
    "Бейне мониторингі",
    "Оқиғалар және есептер",
    "Мұғалімге нұсқаулық",
    "Жүйе туралы",
]

page = top_nav(NAV_PAGES, "Жүйе дайын")


# -------------------- 1. Dashboard --------------------
if page == "Басты бет":
    st.title("NAZAR")
    st.subheader("Мектеп қауіпсіздігіне арналған педагогтің көмекші панелі")
    st.caption("Демонстрациялық орта | Барлық қорытындыны педагог өзі жасайды")
    st.divider()

    pending, reviewed, follow_up, events = get_event_counts()
    try:
        analyses = pd.read_sql_query(
            "SELECT * FROM analyses ORDER BY id DESC",
            sqlite3.connect(DB_PATH),
        )
    except Exception:
        analyses = pd.DataFrame()

    reports = get_video_reports()
    reviews = get_pedagog_reviews()

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Тіркелген жазбалар", len(events))
    c2.metric("Қаралған жазбалар", reviewed)
    c3.metric("Бейне есептері", len(reports))
    c4.metric("Педагог пікірлері", len(reviews))

    st.divider()
    left, right = st.columns(2)
    with left:
        st.subheader("Соңғы журнал жазбалары")
        if events.empty:
            st.info("Әзірге журнал жазбалары жоқ.")
        else:
            st.dataframe(
                events.head(5).rename(columns={
                    "created_at": "Уақыты",
                    "event_type": "Санаты",
                    "description": "Түсініктеме",
                    "status": "Мәртебесі",
                }).drop(columns=["id"], errors="ignore"),
                use_container_width=True,
                hide_index=True,
            )
    with right:
        st.subheader("Соңғы педагог пікірлері")
        if reviews.empty:
            st.info("Colab-тан импортталған пікірлер әзірге жоқ.")
        else:
            st.dataframe(
                reviews.head(5).rename(columns={
                    "id": "ID",
                    "clip_name": "Клип",
                    "teacher_note": "Педагог пікірі",
                    "review_status": "Мәртебесі",
                    "saved_at": "Уақыты",
                }),
                use_container_width=True,
                hide_index=True,
            )

    st.caption(
        "Визуалды өзгеріс немесе қозғалыс көрсеткіші адамның ниетін, "
        "буллингті не нақты әрекетті анықтамайды."
    )


# -------------------- 2. Video monitoring --------------------
elif page == "Бейне мониторингі":
    page_header(
        "01", "Бейне мониторингі",
        "Мұғалімге арналған ықшам бақылау және тексеру экраны",
        badge="Мұғалім тексереді",
    )

    with st.expander("Telegram хабарламасын баптау", expanded=False):
        st.write(
            "Telegram-бот арқылы мұғалімге жаңа тексеру үзіндісі сақталғаны туралы хабар келеді. "
            "Бот токенін және жеке чат ID-ді Windows терминалында орнатыңыз."
        )
        token_ready = bool(get_app_secret("QORGAU_TELEGRAM_BOT_TOKEN"))
        chat_ready = bool(get_app_secret("QORGAU_TELEGRAM_CHAT_ID"))
        if token_ready and chat_ready:
            st.success("Telegram баптаулары енгізілген.")
        else:
            st.warning("Telegram баптауы толық емес: Bot Token және Chat ID қажет.")

        st.markdown("**Windows CMD мысалы** (мәндерді өз деректеріңізбен ауыстырыңыз):")
        st.code(
            'set "QORGAU_TELEGRAM_BOT_TOKEN=123456:ABC..."\n'
            'set "QORGAU_TELEGRAM_CHAT_ID=123456789"\n'
            'streamlit run app.py',
            language="bat",
        )
        st.caption(
            "Бот токенін ешкімге жібермеңіз және кодқа жазбаңыз. "
            "Осы айнымалыларды Streamlit іске қосылатын сол CMD терезесінде орнатыңыз."
        )

        if st.button("Telegram-ға тест хабарлама жіберу", key="test_qorgau_telegram"):
            ok, result = send_telegram_notification(
                "NAZAR — тест",
                "Telegram хабарлама арнасы жұмыс істеп тұр."
            )
            if ok:
                st.success(result)
            else:
                st.error(result)

        if st.button("Telegram-ға тест скриншот жіберу", key="test_qorgau_telegram_photo"):
            try:
                import cv2
                import numpy as np
                test_image = np.zeros((360, 640, 3), dtype=np.uint8)
                test_image[:] = (245, 248, 252)
                cv2.putText(
                    test_image, "NAZAR - TEST PHOTO", (35, 100),
                    cv2.FONT_HERSHEY_SIMPLEX, 1.0, (35, 75, 120), 2, cv2.LINE_AA
                )
                cv2.putText(
                    test_image, "Telegram photo delivery check", (35, 155),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.65, (70, 70, 70), 2, cv2.LINE_AA
                )
                ok, encoded = cv2.imencode(".jpg", test_image)
                if not ok:
                    st.error("Тест суретін JPEG форматына айналдыру мүмкін болмады.")
                else:
                    sent, result = send_telegram_photo(
                        encoded.tobytes(),
                        "NAZAR: тест скриншоты. Егер осы сурет келсе, Telegram photo арнасы жұмыс істейді."
                    )
                    if sent:
                        st.success(result)
                    else:
                        st.error(result)
            except Exception as error:
                st.error(f"Тест скриншот қатесі: {error}")

    demo_tab, live_tab = st.tabs(["Демо-видео", "LIVE камера"])

    with demo_tab:
        st.subheader("Демонстрациялық бейнені тексеру")
        video_file = st.file_uploader(
            "Бейне жүктеу",
            type=["mp4", "avi", "mov"],
            key="unified_demo_video",
        )

        if video_file is not None:
            st.video(video_file)

            if st.button(
                "Бейнені талдау және тексеру үзінділерін дайындау",
                type="primary",
                key="auto_visual_analysis",
            ):
                try:
                    with st.spinner("Бейне өңделіп жатыр..."):
                        analysis_result = analyze_video_for_visual_changes(
                            video_file.getvalue(), video_file.name
                        )
                        saved_clip_rows = []
                        for clip in analysis_result["clips"]:
                            clip_id = save_generated_clip_bytes(
                                clip["name"], clip["bytes"]
                            )
                            saved_clip_rows.append({
                                "clip_id": clip_id,
                                "name": clip["name"],
                                "start": clip["start"],
                                "end": clip["end"],
                                "frames": clip["frames"],
                            })

                        run_id = save_visual_analysis_record(
                            "Демонстрациялық бейне", analysis_result, saved_clip_rows
                        )
                        st.session_state["qorgau_current_run_id"] = run_id
                        st.session_state["qorgau_current_source"] = video_file.name
                    st.success(
                        f"Тексеруге арналған {len(saved_clip_rows)} үзінді дайын."
                    )
                except Exception as error:
                    st.error(f"Бейнені өңдеу кезінде қате: {error}")

            current_run_id = st.session_state.get("qorgau_current_run_id")
            if current_run_id and st.session_state.get("qorgau_current_source") == video_file.name:
                current_intervals = get_visual_analysis_intervals(current_run_id)

                if current_intervals.empty:
                    st.info("Тексеруге ұсынылатын визуал өзгеріс аралығы табылмады.")
                else:
                    st.markdown("### Назар аударуды қажет ететін үзінділер")
                    st.caption(
                        "Бұл үзінділер кадрлар арасындағы визуал өзгеріс бойынша таңдалды. "
                        "Олар қауіпті әрекетті автоматты түрде растамайды."
                    )

                    for _, clip_row in current_intervals.iterrows():
                        clip_id = int(clip_row["clip_id"]) if pd.notna(clip_row["clip_id"]) else None
                        if clip_id is None:
                            continue

                        clip_path = BASE_DIR / str(clip_row["clip_path"])
                        with st.container(border=True):
                            st.markdown(
                                f"**Тексеру үзіндісі · {float(clip_row['start_sec']):.1f}–"
                                f"{float(clip_row['end_sec']):.1f} секунд**"
                            )

                            if clip_path.exists():
                                preview_path, preview_error = get_browser_compatible_video(
                                    clip_path, clip_id
                                )
                                if preview_path:
                                    st.video(preview_path.read_bytes(), format="video/mp4")
                                else:
                                    st.video(clip_path.read_bytes(), format="video/mp4")
                                    st.caption(preview_error or "")

                            ai_key = f"qorgau_ai_clip_{clip_id}"
                            st.caption(
                                "Демо сынағы: осы үзіндінің бірнеше кадры AI-ға талдау үшін "
                                "жіберіледі. Тек сахналанған, жеке тұлғаны анықтауға мүмкіндік "
                                "бермейтін және жіберуге рұқсат етілген материалды пайдаланыңыз."
                            )
                            consent_key = f"demo_ai_consent_{clip_id}"
                            demo_consent = st.checkbox(
                                "Бұл — арнайы дайындалған, тұлғаны анықтамайтын демо-видео және "
                                "кадрларды AI сервисіне жіберуге рұқсатым бар",
                                key=consent_key,
                            )
                            if st.button(
                                "Видео мазмұнын AI арқылы талдау",
                                key=f"ai_explain_{clip_id}",
                                disabled=not demo_consent,
                            ):
                                try:
                                    if not clip_path.exists():
                                        st.error("Видеоүзінді файлы табылмады.")
                                    else:
                                        with st.spinner(
                                            "AI видеоүзіндінің кадрларын қарап, түсіндірме дайындап жатыр..."
                                        ):
                                            st.session_state[ai_key] = (
                                                analyze_demo_clip_with_vision_ai(clip_path)
                                            )
                                except ImportError:
                                    st.error("OpenAI кітапханасы жоқ. Терминалда: pip install openai")
                                except Exception as error:
                                    st.error(f"AI талдауы орындалмады: {error}")

                            if st.session_state.get(ai_key):
                                st.markdown("**AI-дің алдын ала байқауы**")
                                st.write(st.session_state[ai_key])
                                st.caption(
                                    "AI түсіндірмесі — алдын ала байқау ғана. Мұғалім видеоның "
                                    "толық контекстін өзі тексеріп, шешім қабылдайды."
                                )

                            st.markdown("**Мұғалімнің пікірі**")
                            current_note = str(clip_row["teacher_note"] or "")
                            current_status = str(clip_row["review_status"] or "Қаралмады")
                            with st.form(f"teacher_review_inline_{clip_id}"):
                                teacher_note = st.text_area(
                                    "Қарау нәтижесі",
                                    value=current_note,
                                    placeholder="Мысалы: Үзінді қаралды. Оқушылардың жағдайы тексерілді...",
                                    key=f"teacher_note_{clip_id}",
                                    label_visibility="collapsed",
                                )
                                status_options = [
                                    "Қаралмады",
                                    "Қаралды — жағдай расталмады",
                                    "Қосымша тексеру қажет",
                                    "Көмек көрсетілді",
                                ]
                                if current_status not in status_options:
                                    current_status = "Қаралмады"
                                status = st.selectbox(
                                    "Тексеру мәртебесі",
                                    status_options,
                                    index=status_options.index(current_status),
                                    key=f"teacher_status_{clip_id}",
                                )
                                if st.form_submit_button("Пікірді сақтау", type="primary"):
                                    update_saved_clip_review(clip_id, teacher_note, status)
                                    st.success("Пікір осы видеоүзіндіге сақталды.")
                                    st.rerun()

    with live_tab:
        st.subheader("LIVE камера — қозғалыс белсенділігін бақылау")
        live_telegram_token = get_app_secret("QORGAU_TELEGRAM_BOT_TOKEN")
        live_telegram_chat_id = get_app_secret("QORGAU_TELEGRAM_CHAT_ID")
        if not live_telegram_token or not live_telegram_chat_id:
            st.warning(
                "LIVE Telegram ескертуі қосылмаған. Streamlit Cloud → App settings → Secrets "
                "ішінде QORGAU_TELEGRAM_BOT_TOKEN және QORGAU_TELEGRAM_CHAT_ID енгізіңіз."
            )
        live_threshold = st.slider(
            "Қозғалыс өзгерісінің сезімталдығы",
            min_value=5,
            max_value=45,
            value=18,
            step=1,
            help="Төмен мән — сезімталдау. Жарықтың өзгеруі де көрсеткішке әсер етуі мүмкін.",
            key="qorgau_live_threshold",
        )

        try:
            import cv2
            import numpy as np
            from streamlit_webrtc import webrtc_streamer, WebRtcMode, VideoProcessorBase

            class QorgauLiveMotionProcessor(VideoProcessorBase):
                def __init__(self):
                    self.previous_gray = None
                    self.motion_score = 0.0
                    self.status = "Камера іске қосылуын күтуде"
                    self.frames_seen = 0
                    self.last_alert_time = 0.0
                    self.was_over_threshold = False

                def recv(self, frame):
                    image = frame.to_ndarray(format="bgr24")
                    height, width = image.shape[:2]
                    scale = min(1.0, 320 / max(height, width))
                    small = cv2.resize(
                        image,
                        (max(1, int(width * scale)), max(1, int(height * scale)))
                    )
                    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
                    gray = cv2.GaussianBlur(gray, (5, 5), 0)

                    if self.previous_gray is not None:
                        difference = cv2.absdiff(gray, self.previous_gray)
                        self.motion_score = float(np.mean(difference))
                        if self.motion_score >= live_threshold:
                            self.status = "Қозғалыс өзгерісі жоғары — мұғалім тексеруі ұсынылады"
                            color = (0, 165, 255)

                            # Telegram-ға скриншот жіберу; бір минуттық қайталама хабар шектеуі.
                            now = time.time()
                            if now - self.last_alert_time >= 60:
                                ok, encoded = cv2.imencode(
                                    ".jpg", image, [int(cv2.IMWRITE_JPEG_QUALITY), 82]
                                )
                                if ok:
                                    caption = (
                                        "🛡️ NAZAR: мұғалім тексеруі ұсынылады.\\n"
                                        f"Қозғалыс өзгерісі: {self.motion_score:.1f}. "
                                        "Бұл автоматты қорытынды емес — мұғалімнің тексеруіне арналған белгі."
                                    )
                                    try:
                                        if not live_telegram_token or not live_telegram_chat_id:
                                            raise RuntimeError("Telegram Secrets бапталмаған.")
                                        _TELEGRAM_ALERT_QUEUE.put_nowait((
                                            encoded.tobytes(), caption,
                                            live_telegram_token, live_telegram_chat_id
                                        ))
                                        self.last_alert_time = now
                                    except queue.Full:
                                        try:
                                            _TELEGRAM_ALERT_RESULTS.put_nowait(
                                                (False, "Telegram кезегi толып тұр: алдыңғы скриншоттар жіберіліп жатыр.")
                                            )
                                        except queue.Full:
                                            pass
                            self.was_over_threshold = True
                        else:
                            self.status = "Қозғалыс өзгерісі қалыпты деңгейде"
                            color = (60, 180, 75)
                            self.was_over_threshold = False
                    else:
                        self.status = "Кадрлар салыстырылып жатыр"
                        color = (255, 200, 0)

                    self.previous_gray = gray
                    self.frames_seen += 1

                    cv2.rectangle(image, (10, 10), (min(width - 10, 720), 82), (20, 28, 42), -1)
                    cv2.putText(
                        image,
                        f"NAZAR LIVE | Motion: {self.motion_score:.1f}",
                        (22, 38),
                        cv2.FONT_HERSHEY_SIMPLEX,
                        0.62,
                        (255, 255, 255),
                        2,
                        cv2.LINE_AA,
                    )
                    cv2.putText(
                        image,
                        self.status[:75],
                        (22, 66),
                        cv2.FONT_HERSHEY_SIMPLEX,
                        0.48,
                        color,
                        1,
                        cv2.LINE_AA,
                    )
                    return frame.from_ndarray(image, format="bgr24")

            webrtc_streamer(
                key="qorgau_live_motion_demo",
                mode=WebRtcMode.SENDRECV,
                video_processor_factory=QorgauLiveMotionProcessor,
                media_stream_constraints={
                    "video": {
                        "width": {"ideal": 640},
                        "height": {"ideal": 480},
                        "frameRate": {"ideal": 15, "max": 20},
                    },
                    "audio": False,
                },
                async_processing=True,
            )
        except ImportError:
            st.warning(
                "LIVE қозғалыс демонстрациясы үшін терминалда: "
                "pip install streamlit-webrtc opencv-python numpy"
            )
        except Exception as error:
            st.error(f"LIVE камераны іске қосу қатесі: {error}")


# -------------------- 3. Events and reports --------------------
elif page == "Оқиғалар және есептер":
    page_header(
        "02", "Оқиғалар және есептер",
        "Журнал, бейне есептері және педагог пікірлері бір жерде",
    )

    event_tab, reports_tab = st.tabs([
        "Оқиғалар архиві",
        "Есептер",
    ])

    # Бірінші панельге оқиғалар журналы, бейне үзінділері және архив біріктірілді.
    # Екінші панельге автоматты талдау, AI түсіндірмесі және есептер біріктірілді.
    clips_tab = event_tab
    archive_tab = event_tab
    auto_tab = reports_tab
    ai_tab = reports_tab
    video_tab = reports_tab
    motion_tab = reports_tab

    with clips_tab:
        st.subheader("Бейне үзінділерін сақтау және қарау")
        st.info(
            "Жүйе автоматты дайындаған немесе бұрыннан бар бейне үзінділерін осы жерден қарап, "
            "педагогтің пікірін және тексеру мәртебесін сақтауға болады. "
            "Клиптер автоматты түрде әрекетке немесе буллингке жіктелмейді."
        )

        uploaded_clips = st.file_uploader(
            "Colab-тан жүктелген клиптерді таңдаңыз",
            type=["mp4", "mov", "avi"],
            accept_multiple_files=True,
            key="persistent_clip_upload",
        )

        if uploaded_clips and st.button("Таңдалған клиптерді сақтау", key="save_uploaded_clips"):
            saved_count = 0
            for uploaded_clip in uploaded_clips:
                try:
                    save_uploaded_clip(uploaded_clip)
                    saved_count += 1
                except Exception as error:
                    st.error(f"{uploaded_clip.name}: {error}")
            if saved_count:
                st.success(f"{saved_count} клип NAZAR жүйесіне сақталды.")
                st.rerun()

        st.divider()
        saved_clips = get_saved_clips()

        if saved_clips.empty:
            st.info("Әзірге сақталған бейне үзінділері жоқ.")
        else:
            st.metric("Сақталған клиптер", len(saved_clips))
            clip_choices = {
                f"№{int(row['clip_id'])} | {row['clip_name']} | {row['saved_at']}": int(row["clip_id"])
                for _, row in saved_clips.iterrows()
            }
            chosen_label = st.selectbox(
                "Қарау үшін клип таңдаңыз",
                list(clip_choices.keys()),
                key="choose_saved_clip",
            )
            chosen_id = clip_choices[chosen_label]
            selected_clip = saved_clips[saved_clips["clip_id"] == chosen_id].iloc[0]
            clip_path = BASE_DIR / selected_clip["clip_path"]

            if clip_path.exists():
                preview_path, preview_error = get_browser_compatible_video(
                    clip_path, chosen_id
                )
                if preview_path:
                    st.video(preview_path.read_bytes(), format="video/mp4")
                else:
                    # Кодек қолжетімсіз болса да, түпнұсқаны көрсетуге әрекет жасаймыз.
                    st.video(clip_path.read_bytes(), format="video/mp4")
                    st.warning(preview_error)
            else:
                st.error("Клип файлы табылмады. qorgau_data/clips бумасын тексеріңіз.")

            st.caption(f"Сақталған уақыты: {selected_clip['saved_at']}")
            st.write("**Қазіргі мәртебесі:**", selected_clip["review_status"])

            with st.form(f"clip_review_form_{chosen_id}"):
                statuses = ["Қаралмады", "Қаралды", "Қосымша тексеру қажет"]
                current_status = selected_clip["review_status"]
                status_index = statuses.index(current_status) if current_status in statuses else 0
                clip_status = st.selectbox(
                    "Тексеру мәртебесі",
                    statuses,
                    index=status_index,
                )
                clip_note = st.text_area(
                    "Педагогтің бейтарап пікірі",
                    value=selected_clip["teacher_note"] or "",
                    placeholder="Клипті қарап шыққаннан кейінгі түсініктемені жазыңыз...",
                )
                save_clip_review = st.form_submit_button("Пікір мен мәртебені сақтау")

                if save_clip_review:
                    update_saved_clip_review(chosen_id, clip_note, clip_status)
                    st.success("Клипке қатысты пікір сақталды.")
                    st.rerun()

            st.download_button(
                "Қажет болса, клипті жүктеу",
                data=clip_path.read_bytes() if clip_path.exists() else b"",
                file_name=selected_clip["clip_name"],
                mime="video/mp4",
                disabled=not clip_path.exists(),
                key=f"download_saved_clip_{chosen_id}",
            )

            st.download_button(
                "Клиптер тізімін CSV жүктеу",
                data=saved_clips.drop(columns=["clip_path"]).to_csv(index=False).encode("utf-8-sig"),
                file_name="qorgau_clip_reviews.csv",
                mime="text/csv",
                key="download_clip_review_list",
            )

    with archive_tab:
        st.subheader("Тексерілген бейне үзінділерінің архиві")
        st.caption(
            "Сақталған демо-клиптер, мұғалім пікірлері және тексеру мәртебелері "
            "осы жерде SQLite дерекқорында сақталады."
        )

        archive_clips = get_saved_clips()
        if archive_clips.empty:
            st.info("Архив әзірге бос. «Бейне үзінділері» бөлімінде клип сақтаңыз.")
        else:
            total_count = len(archive_clips)
            reviewed_count = int((archive_clips["review_status"] == "Қаралды").sum())
            pending_count = int((archive_clips["review_status"] == "Қаралмады").sum())
            extra_count = int((archive_clips["review_status"] == "Қосымша тексеру қажет").sum())

            metric_a, metric_b, metric_c, metric_d = st.columns(4)
            metric_a.metric("Барлық үзінді", total_count)
            metric_b.metric("Қаралды", reviewed_count)
            metric_c.metric("Қаралмады", pending_count)
            metric_d.metric("Қосымша тексеру", extra_count)

            search_text = st.text_input(
                "Клип атауы немесе мұғалім пікірі бойынша іздеу",
                key="archive_search_text",
                placeholder="Мысалы: review немесе бақылау..."
            )
            status_filter = st.selectbox(
                "Мәртебе бойынша сүзу",
                ["Барлығы", "Қаралмады", "Қаралды", "Қосымша тексеру қажет"],
                key="archive_status_filter",
            )

            filtered_archive = archive_clips.copy()
            if status_filter != "Барлығы":
                filtered_archive = filtered_archive[
                    filtered_archive["review_status"] == status_filter
                ]
            if search_text.strip():
                needle = search_text.strip().lower()
                mask = (
                    filtered_archive["clip_name"].fillna("").str.lower().str.contains(needle, regex=False)
                    | filtered_archive["teacher_note"].fillna("").str.lower().str.contains(needle, regex=False)
                )
                filtered_archive = filtered_archive[mask]

            st.caption(f"Табылған жазба: {len(filtered_archive)}")
            if filtered_archive.empty:
                st.info("Бұл сүзгіге сәйкес архив жазбасы табылмады.")
            else:
                for _, archive_row in filtered_archive.iterrows():
                    archive_id = int(archive_row["clip_id"])
                    archive_path = BASE_DIR / archive_row["clip_path"]
                    archive_title = (
                        f"№{archive_id} · {archive_row['clip_name']} · "
                        f"{archive_row['review_status']}"
                    )
                    with st.expander(archive_title, expanded=False):
                        st.write(f"**Сақталған уақыты:** {archive_row['saved_at']}")
                        st.write(f"**Тексеру мәртебесі:** {archive_row['review_status']}")
                        st.write("**Мұғалім пікірі:**")
                        note_value = archive_row["teacher_note"]
                        st.write(note_value if note_value and str(note_value).strip() else "Пікір әлі енгізілмеген.")

                        if archive_path.exists():
                            preview_path, preview_error = get_browser_compatible_video(
                                archive_path, archive_id
                            )
                            if preview_path:
                                st.video(preview_path.read_bytes(), format="video/mp4")
                            else:
                                st.video(archive_path.read_bytes())
                                if preview_error:
                                    st.caption(preview_error)
                            st.download_button(
                                "Архивтегі видеоны жүктеу",
                                data=archive_path.read_bytes(),
                                file_name=archive_row["clip_name"],
                                mime="video/mp4",
                                key=f"archive_download_{archive_id}",
                            )
                        else:
                            st.error("Архивтегі видео файлы табылмады.")

                        with st.form(f"archive_edit_review_{archive_id}"):
                            archive_statuses = ["Қаралмады", "Қаралды", "Қосымша тексеру қажет"]
                            current_status = archive_row["review_status"]
                            archive_status_index = (
                                archive_statuses.index(current_status)
                                if current_status in archive_statuses else 0
                            )
                            revised_status = st.selectbox(
                                "Мәртебені жаңарту",
                                archive_statuses,
                                index=archive_status_index,
                            )
                            revised_note = st.text_area(
                                "Мұғалім пікірін толықтыру немесе өзгерту",
                                value=archive_row["teacher_note"] or "",
                                key=f"archive_note_{archive_id}",
                            )
                            if st.form_submit_button("Архивтегі пікірді сақтау"):
                                update_saved_clip_review(
                                    archive_id, revised_note, revised_status
                                )
                                st.success("Пікір мен мәртебе архивке сақталды.")
                                st.rerun()

            st.download_button(
                "Архив тізімін Excel/CSV үшін жүктеу (CSV)",
                data=filtered_archive.drop(columns=["clip_path"]).to_csv(index=False).encode("utf-8-sig"),
                file_name="qorgau_archive.csv",
                mime="text/csv",
                key="download_qorgau_archive",
            )

    with event_tab:
        st.subheader("Жаңа журнал жазбасын енгізу")
        with st.form("combined_event_form"):
            event_type = st.selectbox(
                "Жазба санаты",
                [
                    "Визуалды өзгеріс (педагог тексеруі үшін)",
                    "Педагог байқаған жағдай",
                    "Қосымша тексеру қажет",
                ],
            )
            description = st.text_area(
                "Бейтарап түсініктеме",
                placeholder="Байқалған жағдайды нақты әрі бейтарап сипаттаңыз...",
            )
            submitted = st.form_submit_button("Жазбаны сақтау")
            if submitted:
                if description.strip():
                    save_journal_event(event_type, description.strip())
                    st.success("Жазба сақталды.")
                    st.rerun()
                else:
                    st.warning("Түсініктеме енгізіңіз.")

        st.divider()
        events = get_journal_events()
        if events.empty:
            st.info("Әзірге журнал жазбалары жоқ.")
        else:
            st.metric("Журнал жазбалары", len(events))
            for _, event in events.iterrows():
                event_id = int(event["id"])
                with st.expander(
                    f"{event['event_type']} | {event['created_at']}"
                ):
                    st.write("**Түсініктеме:**", event["description"])
                    st.write("**Мәртебесі:**", event["status"])
                    statuses = ["Күтуде", "Қаралды", "Қосымша бақылау"]
                    current = event["status"] if event["status"] in statuses else statuses[0]
                    new_status = st.selectbox(
                        "Тексеру мәртебесі",
                        statuses,
                        index=statuses.index(current),
                        key=f"combined_status_{event_id}",
                    )
                    new_note = st.text_area(
                        "Педагогтің қорытынды түсініктемесі",
                        value=event["description"] or "",
                        key=f"combined_note_{event_id}",
                    )
                    if st.button("Өзгерістерді сақтау", key=f"combined_save_{event_id}"):
                        update_journal_review(event_id, new_status, new_note)
                        st.success("Өзгерістер сақталды.")
                        st.rerun()

            st.download_button(
                "Оқиғалар журналын CSV жүктеу",
                data=events.to_csv(index=False).encode("utf-8-sig"),
                file_name="qorgau_events.csv",
                mime="text/csv",
            )

    with auto_tab:
        st.subheader("Автоматты визуал талдау нәтижелері")
        st.info(
            "Бұл бөлім кадрлар арасындағы жалпы визуал өзгерістерден жасалған "
            "қарау аралықтарын көрсетеді. Нәтиже буллингті, ниетті немесе нақты "
            "әрекетті анықтамайды; әр үзіндіні педагог өзі тексереді."
        )
        analysis_runs = get_visual_analysis_runs()
        if analysis_runs.empty:
            st.info(
                "Әзірге автоматты талдау тарихы жоқ. "
                "«Бейне мониторингі» бөлімінен бейне жүктеп, талдауды іске қосыңыз."
            )
        else:
            st.metric("Автоматты талдау саны", len(analysis_runs))
            run_options = {
                f"№{int(row['run_id'])} | {row['source_name']} | {row['created_at']}":
                    int(row["run_id"])
                for _, row in analysis_runs.iterrows()
            }
            chosen_run_label = st.selectbox(
                "Талдау жазбасын таңдаңыз",
                list(run_options.keys()),
                key="choose_visual_analysis_run",
            )
            chosen_run_id = run_options[chosen_run_label]
            chosen_run = analysis_runs[
                analysis_runs["run_id"] == chosen_run_id
            ].iloc[0]

            m1, m2, m3, m4 = st.columns(4)
            m1.metric("Оқылған кадр", int(chosen_run["frame_count"] or 0))
            m2.metric("Ұзақтығы", f'{chosen_run["duration"] or 0:.2f} сек')
            m3.metric("Ұсынылған аралық", int(chosen_run["interval_count"] or 0))
            m4.metric("Шектен асқан кадр", int(chosen_run["exceed_count"] or 0))

            intervals = get_visual_analysis_intervals(chosen_run_id)
            if intervals.empty:
                st.info("Бұл бейнеде сақтау үшін уақыт аралығы қалыптаспаған.")
            else:
                display_intervals = intervals.rename(columns={
                    "clip_name": "Үзінді атауы",
                    "start_sec": "Басталуы (сек)",
                    "end_sec": "Аяқталуы (сек)",
                    "change_frames": "Өзгеріс байқалған кадр",
                    "review_status": "Педагог мәртебесі",
                    "teacher_note": "Педагог пікірі",
                })
                st.dataframe(
                    display_intervals[
                        ["Үзінді атауы", "Басталуы (сек)", "Аяқталуы (сек)",
                         "Өзгеріс байқалған кадр", "Педагог мәртебесі", "Педагог пікірі"]
                    ],
                    use_container_width=True,
                    hide_index=True,
                )
                interval_options = {
                    f"{row['clip_name']} | {row['start_sec']:.2f}–{row['end_sec']:.2f} сек":
                        int(row["clip_id"])
                    for _, row in intervals.iterrows()
                    if pd.notna(row["clip_id"])
                }
                if interval_options:
                    selected_interval_label = st.selectbox(
                        "Қарау үшін үзіндіні таңдаңыз",
                        list(interval_options.keys()),
                        key=f"visual_interval_{chosen_run_id}",
                    )
                    selected_clip_id = interval_options[selected_interval_label]
                    clip_row = intervals[intervals["clip_id"] == selected_clip_id].iloc[0]
                    selected_path = BASE_DIR / str(clip_row["clip_path"])
                    if selected_path.exists():
                        preview_path, preview_error = get_browser_compatible_video(
                            selected_path, selected_clip_id
                        )
                        if preview_path:
                            st.video(preview_path.read_bytes(), format="video/mp4")
                        else:
                            st.video(selected_path.read_bytes(), format="video/mp4")
                            st.warning(preview_error)
                        st.download_button(
                            "Қажет болса, осы үзіндіні жүктеу",
                            data=selected_path.read_bytes(),
                            file_name=str(clip_row["clip_name"]),
                            mime="video/mp4",
                            key=f"download_auto_clip_{selected_clip_id}",
                        )
                        st.caption(
                            "Пікір мен тексеру мәртебесін «Бейне үзінділері» "
                            "қойындысынан енгізуге болады."
                        )
                    else:
                        st.error("Үзінді файлы табылмады. qorgau_data/clips бумасын тексеріңіз.")


    with ai_tab:
        st.subheader("Бұлттық AI — талдау нәтижесін түсіндіру")
        st.info(
            "AI тек бейнеден алынған бейтарап техникалық көрсеткіштерді түсіндіреді. "
            "Бейне, кадрлар, оқушының аты-жөні және файл атауы бұлтқа жіберілмейді. "
            "AI буллингті, кінәні немесе адамның ниетін анықтамайды. Соңғы шешімді педагог қабылдайды."
        )

        analysis_runs_for_ai = get_visual_analysis_runs()
        if analysis_runs_for_ai.empty:
            st.warning("Алдымен «Бейне мониторингі» бөлімінде бейнеге визуал талдау жасаңыз.")
        else:
            ai_run_options = {
                f"Талдау №{int(row['run_id'])} | {row['created_at']}":
                    int(row["run_id"])
                for _, row in analysis_runs_for_ai.iterrows()
            }
            ai_run_label = st.selectbox(
                "AI түсіндірмесін жасау үшін талдауды таңдаңыз",
                list(ai_run_options.keys()),
                key="cloud_ai_run_choice",
            )
            ai_run_id = ai_run_options[ai_run_label]
            ai_run = analysis_runs_for_ai[
                analysis_runs_for_ai["run_id"] == ai_run_id
            ].iloc[0]
            ai_intervals = get_visual_analysis_intervals(ai_run_id)

            st.caption(
                "Жіберілетін деректер: бейненің ұзақтығы, кадр жиілігі, "
                "жалпы кадр саны, визуал өзгеріс аралықтарының саны мен уақыттары. "
                "Жіберілмейтін деректер: бейне және оқушыларды анықтайтын мәліметтер."
            )

            if st.button("AI арқылы бейтарап түсіндірме алу", key="run_cloud_ai_explanation"):
                try:
                    from openai import OpenAI
                    import os

                    api_key = get_app_secret("OPENAI_API_KEY")
                    if not api_key:
                        st.error(
                            "OPENAI_API_KEY табылмады. Алдымен Windows жүйесінде API кілтін "
                            "қорғалған орта айнымалысы ретінде орнатыңыз, содан кейін терминалды "
                            "жауып, жаңадан ашыңыз."
                        )
                    else:
                        # Only anonymized technical aggregates are sent. No video, frames,
                        # original filename, student names, notes, or identifying metadata.
                        interval_payload = []
                        for _, interval in ai_intervals.iterrows():
                            interval_payload.append({
                                "start_seconds": round(float(interval["start_sec"] or 0), 2),
                                "end_seconds": round(float(interval["end_sec"] or 0), 2),
                                "changed_frame_count": int(interval["change_frames"] or 0),
                            })

                        safe_payload = {
                            "video_duration_seconds": round(float(ai_run["duration"] or 0), 2),
                            "frames_processed": int(ai_run["frame_count"] or 0),
                            "frames_per_second": round(float(ai_run["fps"] or 0), 2),
                            "visual_change_threshold": round(float(ai_run["threshold"] or 0), 3),
                            "frames_above_threshold": int(ai_run["exceed_count"] or 0),
                            "suggested_review_interval_count": int(ai_run["interval_count"] or 0),
                            "intervals": interval_payload,
                        }

                        client = OpenAI(api_key=api_key)
                        with st.spinner("AI техникалық көрсеткіштерді түсіндіріп жатыр..."):
                            response = client.responses.create(
                                model=os.environ.get("OPENAI_MODEL", "gpt-5.5"),
                                instructions=(
                                    "Сен NAZAR жүйесіндегі педагогке арналған бейтарап "
                                    "түсіндіру көмекшісісің. Тек берілген техникалық статистиканы "
                                    "түсіндір. Визуал өзгеріс адамның әрекетін, буллингті, зорлықты, "
                                    "кінәні, ниетті немесе қауіп деңгейін дәлелдемейтінін міндетті "
                                    "түрде айт. Оқушыны немесе адамды жіктеме. Болжам жасама. "
                                    "Қазақ тілінде мына құрылыммен жауап бер: 1) Техникалық нәтиже; "
                                    "2) Бұл нені білдіреді; 3) Нені білдірмейді; "
                                    "4) Педагогке арналған бейтарап тексеру қадамдары; "
                                    "5) Қорытынды. Қысқа әрі түсінікті жаз."
                                ),
                                input=(
                                    "Төмендегі анонимдендірілген техникалық деректерді түсіндір:\n"
                                    + __import__("json").dumps(safe_payload, ensure_ascii=False)
                                ),
                            )
                        st.session_state["qorgau_cloud_ai_result"] = response.output_text
                        st.session_state["qorgau_cloud_ai_run_id"] = ai_run_id
                except ImportError:
                    st.error("OpenAI кітапханасы орнатылмаған. Терминалда: pip install openai")
                except Exception as error:
                    st.error(
                        "AI сұрауын орындау кезінде қате болды. Интернетті, API кілтін және "
                        f"API қолжетімділігін тексеріңіз. Техникалық хабарлама: {error}"
                    )

            if (
                st.session_state.get("qorgau_cloud_ai_run_id") == ai_run_id
                and st.session_state.get("qorgau_cloud_ai_result")
            ):
                st.markdown("#### AI түсіндірмесі")
                st.markdown(st.session_state["qorgau_cloud_ai_result"])
                st.caption(
                    "Ескерту: бұл — техникалық деректерге сүйенген көмекші түсіндірме. "
                    "Ол педагогтің тексеруін және мектептің қауіпсіздік рәсімдерін алмастырмайды."
                )

    with video_tab:
        reports = get_video_reports()
        if reports.empty:
            st.info("Әзірге бейне есептері сақталмаған.")
        else:
            st.metric("Бейне есептері", len(reports))
            st.dataframe(
                reports.rename(columns={
                    "id": "Есеп №",
                    "created_at": "Сақталған уақыты",
                    "filename": "Файл атауы",
                    "frame_count": "Кадр саны",
                    "fps": "FPS",
                    "duration": "Ұзақтығы (сек)",
                    "width": "Ені",
                    "height": "Биіктігі",
                    "teacher_note": "Педагог түсініктемесі",
                    "review_status": "Мәртебесі",
                }),
                use_container_width=True,
                hide_index=True,
            )
            options = {
                f"№{int(row['id'])} | {row['created_at']} | {row['filename']}": int(row["id"])
                for _, row in reports.iterrows()
            }
            label = st.selectbox("Жеке есепті ашу", list(options.keys()))
            selected = get_video_report_by_id(options[label])
            if not selected.empty:
                report_row = selected.iloc[0].to_dict()
                st.markdown("#### Есептің қысқаша мәліметі")
                report_fields = [
                    ("Файл атауы", "filename"),
                    ("Сақталған уақыты", "created_at"),
                    ("Кадр саны", "frame_count"),
                    ("Кадр жиілігі (FPS)", "fps"),
                    ("Ұзақтығы (секунд)", "duration"),
                    ("Ені (пиксель)", "width"),
                    ("Биіктігі (пиксель)", "height"),
                    ("Педагог түсініктемесі", "teacher_note"),
                    ("Тексеру мәртебесі", "review_status"),
                ]
                for label_text, field_name in report_fields:
                    if field_name in report_row:
                        value = report_row.get(field_name)
                        if pd.isna(value):
                            value = "Көрсетілмеген"
                        st.write(f"**{label_text}:** {value}")
            st.download_button(
                "Барлық бейне есептерін CSV жүктеу",
                data=reports.to_csv(index=False).encode("utf-8-sig"),
                file_name="qorgau_video_reports.csv",
                mime="text/csv",
            )

    with motion_tab:
        try:
            analyses = pd.read_sql_query(
                "SELECT * FROM analyses ORDER BY id DESC",
                sqlite3.connect(DB_PATH),
            )
        except Exception:
            analyses = pd.DataFrame()
        if analyses.empty:
            st.info("Әзірге қозғалыс талдаулары сақталмаған.")
        else:
            st.metric("Талдаулар саны", len(analyses))
            st.dataframe(
                analyses.drop(columns=["id"], errors="ignore"),
                use_container_width=True,
                hide_index=True,
            )
            st.download_button(
                "Қозғалыс талдауларын CSV жүктеу",
                data=analyses.to_csv(index=False).encode("utf-8-sig"),
                file_name="qorgau_analysis_history.csv",
                mime="text/csv",
            )

# -------------------- 4. Analytics --------------------
elif page == "Аналитика":
    page_header(
        "05", "Аналитика",
        "Синтетикалық демонстрациялық аймақтық көрсеткіштер",
        badge="Демо деректер",
    )
    st.info(
        "Төмендегі мәндер интерфейсті көрсетуге арналған жасанды деректер. "
        "Олар нақты мектеп оқушылары немесе оқиғалар туралы ақпарат емес."
    )
    zone_values = DEMO_ZONE_VALUES
    render_zone_grid(zone_values)
    st.divider()
    flat_values = [value for row in zone_values for value in row]
    stats = calculate_statistics(flat_values)
    render_zone_chart(flat_values)
    render_demo_kpi(stats)


# -------------------- 5. About --------------------

# -------------------- Teacher guide --------------------
elif page == "Мұғалімге нұсқаулық":
    page_header(
        "03", "Мұғалімге нұсқаулық",
        "NAZAR ескертуін қарау, жағдайды қауіпсіз бағалау және "
        "оқиғаны құжаттау бойынша қысқа әдістемелік көмек.",
    )

    st.info(
        "NAZAR қозғалыс өзгерісін ғана белгілейді. Ескерту оқиғаның, "
        "буллингтің немесе кінәнің дәлелі емес. Әр жағдайды мұғалім өзі тексереді."
    )

    guide_tab1, guide_tab2, guide_tab3 = st.tabs([
        "Ескерту келгенде",
        "Қақтығыс кезінде",
        "Оқиғадан кейін",
    ])

    with guide_tab1:
        st.subheader("Ескерту келгенде не істеу керек?")
        with st.expander("1. Хабарламаны қабылдау және тексеру", expanded=True):
            st.markdown(
                "- Telegram хабарламасындағы скриншотты немесе бейне үзіндіні ашыңыз.\n"
                "- Уақыты мен контекстін тексеріңіз.\n"
                "- Бір ғана кадрға қарап қорытынды жасамаңыз.\n"
                "- Мүмкін болса, жағдайды қауіпсіз жерде тікелей бақылаңыз."
            )
        with st.expander("2. Оқушылармен сөйлесу"):
            st.markdown(
                "- Оқушылармен сабырлы және айыптамай сөйлесіңіз.\n"
                "- Әр қатысушының пікірін бөлек тыңдаңыз.\n"
                "- Куәгерлердің сөзін де бейтарап тыңдаңыз.\n"
                "- Балаларды көпшілік алдында кінәламаңыз немесе мәжбүрлеп татуластырмаңыз."
            )
        with st.expander("3. Қашан қосымша көмек шақыру керек?"):
            st.markdown(
                "- Қауіп жалғасса немесе жағдайды жалғыз бақылау қиын болса, мектеп әкімшілігін шақырыңыз.\n"
                "- Қорқыту, қайталанатын қысым немесе жарақат қаупі байқалса, мектеп психологы мен жауапты мамандарға хабарлаңыз.\n"
                "- Өмірге не денсаулыққа тікелей қауіп болса, мектептің шұғыл әрекет ету тәртібін орындап, жедел қызметтерге хабарласыңыз."
            )

    with guide_tab2:
        st.subheader("Қақтығыс жағдайында әрекет ету алгоритмі")
        st.warning(
            "Мұғалім өз қауіпсіздігіне қатер төндіріп, физикалық араласуға міндетті емес. "
            "Қажет болса, қосымша қызметкерді дереу шақырыңыз."
        )
        conflict_steps = [
            ("Қауіпсіздікті бағалау", "Жағдайдың жалғасып жатқанын, айналадағы қауіптерді және көмек қажеттігін бағалаңыз."),
            ("Қосымша көмек шақыру", "Кезекші әкімшілікке немесе мектептің жауапты қызметкеріне хабарласыңыз."),
            ("Қауіпсіз арақашықтық орнату", "Мүмкін әрі қауіпсіз болса, қатысушыларды бір-бірінен алшақтатып, айналасындағыларды қауіпсіз жерге бағыттаңыз."),
            ("Сабырлы сөйлесу", "Қысқа, анық және бейтарап сөздерді қолданыңыз. Айқайламаңыз, қорқытпаңыз және кінә тағуға асықпаңыз."),
            ("Қажет болса, шұғыл көмек", "Жарақат немесе тікелей қауіп болса, мектеп тәртібіне сай медициналық және жедел көмек шақырыңыз."),
        ]
        for idx, (heading, detail) in enumerate(conflict_steps, start=1):
            with st.container(border=True):
                st.markdown(f"**{idx}. {heading}**")
                st.write(detail)

        st.subheader("Қолдануға болатын бейтарап сөздер")
        st.markdown(
            "- «Қазір тоқтайық. Барлығымыздың қауіпсіздігіміз маңызды».\n"
            "- «Әрқайсыңмен жеке сөйлесіп, не болғанын тыңдаймын».\n"
            "- «Қазір бір-біріңнен арақашықтық сақтаңдар».\n"
            "- «Көмек шақырып жатырмын, сабыр сақтайық»."
        )

    with guide_tab3:
        st.subheader("Оқиғадан кейінгі жұмыс")
        with st.expander("1. Оқушылардың жағдайын тексеру", expanded=True):
            st.markdown(
                "- Қатысушылардың қауіпсіздігін және қажет болса медициналық көмек алуын қамтамасыз етіңіз.\n"
                "- Әр оқушымен жеке сөйлесіп, қолдау қажет пе екенін анықтаңыз.\n"
                "- Қайталану қаупі болса, мектеп психологы мен әкімшілікті қатыстырыңыз."
            )
        with st.expander("2. Оқиғаны бейтарап тіркеу"):
            st.markdown(
                "- Күні, уақыты, орны және өзіңіз тікелей байқаған фактілерді жазыңыз.\n"
                "- Болжамды факт ретінде көрсетпеңіз.\n"
                "- Куәгерлердің сөзін өз пікіріңізден бөлек белгілеңіз.\n"
                "- Бейнежазбаны тек рұқсаты бар қызметкерлермен және мектеп тәртібіне сай бөлісіңіз."
            )
        with st.expander("3. NAZAR архивіне пікір қалдыру"):
            st.markdown(
                "1. «Оқиғалар және есептер» бөліміне өтіңіз.\n"
                "2. «Оқиғалар архиві» панелінен тиісті үзіндіні таңдаңыз.\n"
                "3. Бейнежазбаны қарап, бейтарап пікір енгізіңіз.\n"
                "4. Мәртебесін «Қаралды» немесе «Қосымша тексеру қажет» деп белгілеңіз.\n"
                "5. Өзгерісті сақтаңыз."
            )

        st.success(
            "Есте сақтаңыз: жүйе мұғалімнің кәсіби бағасын алмастырмайды. "
            "Автоматты ескерту тәртіптік шешім қабылдауға өздігінен негіз болмайды."
        )

    st.divider()
    st.caption(
        "Бұл — жалпы әдістемелік нұсқаулық. Мектептің ішкі тәртібі, "
        "балаларды қорғау саясаты және қолданыстағы жергілікті талаптар басым қолданылады."
    )


elif page == "Жүйе туралы":
    page_header(
        "", "NAZAR жүйесі туралы",
        "Мектептегі қауіпсіз орта үшін педагогтің көмекші құралы",
    )
    st.markdown("""
### Жобаның мақсаты
Мектептегі қауіпсіз орта туралы педагогтің жұмысын ұйымдастыруға
көмектесетін демонстрациялық ақпараттық жүйе.

### Технологиялар
- Python
- OpenCV (бейненің техникалық сипаттамалары мен жалпы кадр өзгерістерін талдау үшін)
- Streamlit
- SQLite
- Pandas

### Негізгі мүмкіндіктер
- Демонстрациялық бейнені қарау
- Бейненің техникалық сипаттамаларын алу
- Педагогтің түсініктемесін сақтау
- Оқиғалар журналын жүргізу
- Есептер мен пікірлерді CSV форматында экспорттау
""")
    st.warning(
        "Жүйе адамның ниетін, буллингті немесе нақты әрекетті автоматты "
        "анықтамайды. Бейне бойынша қорытындыны педагог өзі жасайды."
    )

footer("NAZAR © 2026 &nbsp;|&nbsp; Teacher-reviewed demonstration prototype")
