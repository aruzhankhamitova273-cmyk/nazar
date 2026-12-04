
import cv2
import tempfile
import os


def analyze_video_metadata(video_file):
    """
    Бейненің техникалық сипаттамаларын анықтау.
    Адамдарды сәйкестендірмейді және әрекеттерді жіктемейді.
    """

    temp_path = None
    cap = None

    try:
        video_bytes = video_file.getvalue()

        suffix = os.path.splitext(video_file.name)[1] or ".mp4"

        with tempfile.NamedTemporaryFile(
            delete=False,
            suffix=suffix
        ) as temp:
            temp.write(video_bytes)
            temp_path = temp.name

        cap = cv2.VideoCapture(temp_path)

        if not cap.isOpened():
            raise ValueError("Бейне файлын ашу мүмкін болмады.")

        fps = cap.get(cv2.CAP_PROP_FPS)
        frame_count = int(
            cap.get(cv2.CAP_PROP_FRAME_COUNT)
        )

        width = int(
            cap.get(cv2.CAP_PROP_FRAME_WIDTH)
        )

        height = int(
            cap.get(cv2.CAP_PROP_FRAME_HEIGHT)
        )

        duration = (
            frame_count / fps
            if fps > 0 else 0
        )

        return {
            "filename": video_file.name,
            "frame_count": frame_count,
            "fps": round(fps, 2),
            "width": width,
            "height": height,
            "duration": round(duration, 2),
            "status": "success"
        }

    except Exception as error:
        return {
            "status": "error",
            "message": str(error)
        }

    finally:
        if cap is not None:
            cap.release()

        if temp_path and os.path.exists(temp_path):
            os.remove(temp_path)
