import hashlib
import hmac
import io
import time
import qrcode
import qrcode.image.svg

from classroom.models import AttendanceRecord, LectureSession


class AttendanceTokenService:
    BUCKET_SECONDS = 15

    @classmethod
    def compute_bucket(cls, timestamp: float | None = None) -> int:
        ts = time.time() if timestamp is None else float(timestamp)
        return int(ts // cls.BUCKET_SECONDS)

    @classmethod
    def seconds_remaining(cls, timestamp: float | None = None) -> int:
        ts = time.time() if timestamp is None else float(timestamp)
        return max(1, cls.BUCKET_SECONDS - int(ts % cls.BUCKET_SECONDS))

    @classmethod
    def generate_token_and_pin(
        cls, session: LectureSession, bucket: int | None = None
    ) -> tuple[str, str]:
        b = cls.compute_bucket() if bucket is None else int(bucket)
        msg = f"{session.session_code}:{b}".encode("utf-8")
        digest = hmac.new(
            session.hmac_secret.encode("utf-8"), msg, hashlib.sha256
        ).hexdigest()
        token = digest[:12]
        pin = str(int(digest[12:20], 16) % 10000).zfill(4)
        return token, pin

    @classmethod
    def verify_token_or_pin(
        cls,
        session: LectureSession,
        candidate: str,
        timestamp: float | None = None,
    ) -> tuple[bool, str | None]:
        cleaned = str(candidate or "").strip()
        if not cleaned:
            return False, None
        curr_bucket = cls.compute_bucket(timestamp)
        cleaned_lower = cleaned.lower()

        for b in (curr_bucket, curr_bucket - 1):
            expected_token, expected_pin = cls.generate_token_and_pin(session, bucket=b)
            if hmac.compare_digest(cleaned_lower, expected_token):
                return True, AttendanceRecord.CheckInMethod.QR_SCAN
            if hmac.compare_digest(cleaned, expected_pin):
                return True, AttendanceRecord.CheckInMethod.MANUAL_PIN
        return False, None

    @classmethod
    def build_qr_svg(
        cls, session: LectureSession, base_url: str, bucket: int | None = None
    ) -> str:
        token, _ = cls.generate_token_and_pin(session, bucket=bucket)
        target_url = f"{base_url.rstrip('/')}/attend/{session.session_code}/?t={token}"
        img = qrcode.make(
            target_url,
            image_factory=qrcode.image.svg.SvgPathImage,
            box_size=10,
            border=2,
        )
        buf = io.BytesIO()
        img.save(buf)
        return buf.getvalue().decode("utf-8")
