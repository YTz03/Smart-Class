import threading
import cv2
import numpy as np
import onnxruntime as ort
from django.conf import settings
from django.utils import timezone

from classroom.models import LectureSession
from classroom.services.errors import UnreadablePhotoError, ValidationProblemError


class PhotoHeadcountService:
    _session_lock = threading.Lock()
    _ort_session: ort.InferenceSession | None = None

    @classmethod
    def _get_ort_session(cls) -> ort.InferenceSession:
        if cls._ort_session is None:
            with cls._session_lock:
                if cls._ort_session is None:
                    cls._ort_session = ort.InferenceSession(
                        settings.YOLO_MODEL_PATH,
                        providers=["CPUExecutionProvider"],
                    )
        return cls._ort_session

    @staticmethod
    def _letterbox_640(bgr_img: np.ndarray) -> np.ndarray:
        ih, iw = bgr_img.shape[:2]
        scale = min(640.0 / ih, 640.0 / iw)
        nw, nh = int(round(iw * scale)), int(round(ih * scale))
        resized = cv2.resize(bgr_img, (nw, nh), interpolation=cv2.INTER_LINEAR)
        canvas = np.full((640, 640, 3), 114, dtype=np.uint8)
        dw, dh = (640 - nw) // 2, (640 - nh) // 2
        canvas[dh : dh + nh, dw : dw + nw] = resized
        rgb = cv2.cvtColor(canvas, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
        return np.expand_dims(np.transpose(rgb, (2, 0, 1)), axis=0)

    @classmethod
    def count_persons_in_memory(
        cls,
        image_bytes: bytes,
        conf_threshold: float = 0.15,
        nms_threshold: float = 0.45,
    ) -> int:
        if not image_bytes:
            raise UnreadablePhotoError("Uploaded photo is empty.")

        arr = np.frombuffer(image_bytes, dtype=np.uint8)
        img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if img is None:
            raise UnreadablePhotoError(
                "Uploaded bytes could not be decoded as a valid image."
            )

        blob = None
        outputs = None
        try:
            ort_session = cls._get_ort_session()
            input_name = ort_session.get_inputs()[0].name
            blob = cls._letterbox_640(img)
            outputs = ort_session.run(None, {input_name: blob})[0]
            pred = np.squeeze(outputs, axis=0)
            if pred.shape[0] < pred.shape[1] and pred.shape[0] in (84, 85):
                pred = pred.T

            if pred.shape[1] == 84:
                person_scores = pred[:, 4]
            elif pred.shape[1] == 85:
                person_scores = pred[:, 4] * pred[:, 5]
            else:
                raise UnreadablePhotoError(
                    f"Unexpected YOLO output shape {pred.shape}."
                )

            mask = person_scores >= conf_threshold
            filtered = pred[mask]
            scores = person_scores[mask]
            if len(filtered) == 0:
                return 0

            cx, cy, bw, bh = (
                filtered[:, 0],
                filtered[:, 1],
                filtered[:, 2],
                filtered[:, 3],
            )
            x1 = (cx - bw / 2.0).tolist()
            y1 = (cy - bh / 2.0).tolist()
            boxes = [
                [x1[i], y1[i], float(bw[i]), float(bh[i])]
                for i in range(len(filtered))
            ]
            indices = cv2.dnn.NMSBoxes(
                boxes, scores.tolist(), conf_threshold, nms_threshold
            )
            return int(len(indices))
        finally:
            del arr, img, blob, outputs

    @classmethod
    def count_students_from_bytes(
        cls,
        session: LectureSession,
        image_bytes: bytes,
        conf_threshold: float = 0.15,
        nms_threshold: float = 0.45,
    ) -> dict:
        detected = cls.count_persons_in_memory(
            image_bytes,
            conf_threshold=conf_threshold,
            nms_threshold=nms_threshold,
        )
        session.photo_headcount = detected
        session.photo_headcount_adjusted = None
        session.photo_counted_at = timezone.now()
        session.save(
            update_fields=[
                "photo_headcount",
                "photo_headcount_adjusted",
                "photo_counted_at",
            ]
        )
        return {
            "detected_count": detected,
            "effective_headcount": session.effective_headcount(),
            "qr_count": session.checked_in_count(),
            "gap": session.qr_vs_photo_gap(),
        }

    @staticmethod
    def adjust_headcount(session: LectureSession, adjusted_count: int) -> LectureSession:
        try:
            val = int(adjusted_count)
        except (TypeError, ValueError) as exc:
            raise ValidationProblemError("Adjusted headcount must be an integer.") from exc
        if val < 0:
            raise ValidationProblemError("Adjusted headcount cannot be negative.")
        session.photo_headcount_adjusted = val
        if session.photo_counted_at is None:
            session.photo_counted_at = timezone.now()
        session.save(update_fields=["photo_headcount_adjusted", "photo_counted_at"])
        return session
