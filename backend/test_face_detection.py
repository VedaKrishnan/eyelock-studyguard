"""Standalone EyeLock StudyGuard MediaPipe Face Landmarker (VIDEO mode) webcam test."""

from pathlib import Path
import sys
import time

MODEL_PATH = Path(__file__).resolve().parent / "models" / "face_landmarker.task"
WINDOW_TITLE = "EyeLock StudyGuard - Face Detection"

# Standard MediaPipe 478-landmark eye contour & iris indices for clear highlights
_EYE_LANDMARKS = {
    33, 133, 159, 145, 160, 158, 153, 144,
    362, 263, 386, 374, 385, 387, 373, 380,
}
_IRIS_LANDMARKS = {468, 469, 470, 471, 472, 473, 474, 475, 476, 477}


def _check_dependencies():
    try:
        import cv2
        import numpy as np
    except Exception as exc:
        print(f"[ERROR] OpenCV/NumPy import failed: {exc}")
        return None, None, None, None

    try:
        import mediapipe as mp
        from mediapipe.tasks import python as mp_python
        from mediapipe.tasks.python import vision as mp_vision
    except Exception as exc:
        print(
            f"[ERROR] MediaPipe Tasks API import failed ({exc}). "
            "Ensure mediapipe is installed in backend/.venv."
        )
        return cv2, np, None, None

    return cv2, np, mp, (mp_python, mp_vision)


def _open_webcam(cv2, index: int = 0):
    cap = cv2.VideoCapture(index)
    if cap is not None and cap.isOpened():
        return cap
    if cap is not None:
        cap.release()

    # Retry with DirectShow on Windows if default backend fails
    dshow_flag = getattr(cv2, "CAP_DSHOW", None)
    if dshow_flag is not None:
        cap = cv2.VideoCapture(index, dshow_flag)
        if cap is not None and cap.isOpened():
            return cap
        if cap is not None:
            cap.release()
    return None


def main() -> int:
    cv2, np, mp, mp_tasks = _check_dependencies()
    if cv2 is None or mp is None or mp_tasks is None:
        return 1

    if not MODEL_PATH.is_file() or MODEL_PATH.stat().st_size == 0:
        print(f"[ERROR] Missing or empty MediaPipe model file: {MODEL_PATH}")
        print(
            "Download the official model into backend/models/face_landmarker.task from:\n"
            "  https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task"
        )
        return 1

    mp_python, mp_vision = mp_tasks
    landmarker = None
    cap = None

    try:
        options = mp_vision.FaceLandmarkerOptions(
            base_options=mp_python.BaseOptions(model_asset_path=str(MODEL_PATH)),
            running_mode=mp_vision.RunningMode.VIDEO,
            num_faces=2,
            min_face_detection_confidence=0.45,
            min_face_presence_confidence=0.45,
            min_tracking_confidence=0.45,
        )
        landmarker = mp_vision.FaceLandmarker.create_from_options(options)
    except OSError as exc:
        if getattr(exc, "winerror", None) == 4551:
            print(
                "[ERROR] Windows Application Control (Smart App Control / WDAC) blocked MediaPipe's native DLL "
                "(mediapipe/tasks/c/libmediapipe.dll, WinError 4551)."
            )
            print(
                "No MediaPipe Tasks inference can run until this DLL/package is permitted by system policy."
            )
        else:
            print(f"[ERROR] OS error initializing MediaPipe FaceLandmarker: {exc}")
        return 1
    except Exception as exc:
        print(f"[ERROR] Failed to initialize MediaPipe FaceLandmarker in VIDEO mode: {exc}")
        return 1

    try:
        cap = _open_webcam(cv2, index=0)
        if cap is None:
            print(
                "[ERROR] Could not open webcam index 0. "
                "Verify camera connection, Windows camera privacy permissions, and that no other app is locking it."
            )
            return 1

        cv2.namedWindow(WINDOW_TITLE, cv2.WINDOW_NORMAL)
        print(f"[INFO] Running '{WINDOW_TITLE}' using model: {MODEL_PATH}")
        print("[INFO] Press 'Q' inside the video window to exit safely.")

        last_ts_ms = -1
        fps = 0.0
        prev_time = time.perf_counter()
        failed_reads = 0

        while True:
            ok, frame_bgr = cap.read()
            if not ok or frame_bgr is None:
                failed_reads += 1
                if failed_reads >= 15:
                    print("[ERROR] Webcam stopped delivering frames.")
                    return 1
                time.sleep(0.03)
                continue
            failed_reads = 0

            now = time.perf_counter()
            dt = max(now - prev_time, 1e-6)
            prev_time = now
            instant_fps = 1.0 / dt
            fps = instant_fps if fps == 0.0 else (fps * 0.85 + instant_fps * 0.15)

            # Enforce strictly monotonically increasing timestamp required by MediaPipe VIDEO mode
            now_ms = int(now * 1000)
            timestamp_ms = now_ms if now_ms > last_ts_ms else last_ts_ms + 1
            last_ts_ms = timestamp_ms

            h, w = frame_bgr.shape[:2]
            frame_rgb = np.ascontiguousarray(cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB))
            mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=frame_rgb)

            try:
                result = landmarker.detect_for_video(mp_image, timestamp_ms)
                face_landmarks_list = result.face_landmarks or []
            except Exception as exc:
                print(f"[ERROR] MediaPipe FaceLandmarker processing error: {exc}")
                return 1

            face_count = len(face_landmarks_list)
            for face_landmarks in face_landmarks_list:
                for idx, lm in enumerate(face_landmarks):
                    px = int(lm.x * w)
                    py = int(lm.y * h)
                    if 0 <= px < w and 0 <= py < h:
                        if idx in _IRIS_LANDMARKS:
                            cv2.circle(frame_bgr, (px, py), 2, (238, 211, 34), -1)
                        elif idx in _EYE_LANDMARKS:
                            cv2.circle(frame_bgr, (px, py), 2, (255, 180, 60), -1)
                        else:
                            cv2.circle(frame_bgr, (px, py), 1, (80, 220, 120), -1)

            status_text = (
                f"Face Detected ({face_count})" if face_count > 0 else "No Face Detected"
            )
            status_color = (80, 230, 130) if face_count > 0 else (60, 80, 240)

            cv2.rectangle(frame_bgr, (10, 10), (360, 92), (25, 11, 7), -1)
            cv2.rectangle(frame_bgr, (10, 10), (360, 92), (238, 211, 34), 1)
            cv2.putText(
                frame_bgr,
                f"Status: {status_text}",
                (20, 36),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.65,
                status_color,
                2,
                cv2.LINE_AA,
            )
            cv2.putText(
                frame_bgr,
                f"FPS: {fps:.1f}  |  Press Q to quit",
                (20, 72),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.58,
                (245, 240, 230),
                1,
                cv2.LINE_AA,
            )

            cv2.imshow(WINDOW_TITLE, frame_bgr)
            key = cv2.waitKey(1) & 0xFF
            if key in (ord("q"), ord("Q")):
                break

            if cv2.getWindowProperty(WINDOW_TITLE, cv2.WND_PROP_VISIBLE) < 1:
                break

    except KeyboardInterrupt:
        print("\n[INFO] Interrupted by user.")
    finally:
        if cap is not None:
            cap.release()
        if landmarker is not None:
            try:
                landmarker.close()
            except Exception:
                pass
        cv2.destroyAllWindows()
        print("[INFO] Webcam released and OpenCV windows closed.")

    return 0


if __name__ == "__main__":
    sys.exit(main())
