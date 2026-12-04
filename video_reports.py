
from datetime import datetime
import pandas as pd


def create_video_report(metadata, teacher_note=""):
    """Бейне бойынша тексеру есебін қалыптастыру."""

    if metadata.get("status") != "success":
        return None

    report = {
        "Талдау уақыты": datetime.now().strftime(
            "%Y-%m-%d %H:%M:%S"
        ),
        "Файл атауы": metadata["filename"],
        "Кадр саны": metadata["frame_count"],
        "FPS": metadata["fps"],
        "Ұзақтығы (сек)": metadata["duration"],
        "Бейне өлшемі": (
            f'{metadata["width"]} x {metadata["height"]}'
        ),
        "Мұғалімнің түсініктемесі": teacher_note,
        "Тексеру мәртебесі": "Қолмен тексеру қажет"
    }

    return report


def export_video_report(report):
    """Есепті CSV форматына дайындау."""

    if not report:
        return None

    dataframe = pd.DataFrame([report])

    return dataframe.to_csv(
        index=False
    ).encode("utf-8-sig")
