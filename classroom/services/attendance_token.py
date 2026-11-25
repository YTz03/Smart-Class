import hashlib
import hmac
import io
import time
import qrcode
import qrcode.image.svg

from classroom.models import AttendanceRecord, LectureSession


class AttendanceTokenService:
    BUCKET_SECONDS = 15
    QR_GRACE_BUCKETS = 1
    PIN_GRACE_BUCKETS = 1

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
        extra_qr_grace: bool = False,
    ) -> tuple[bool, str | None]:
        cleaned = str(candidate or "").strip()
        if not cleaned:
            return False, None
        curr_bucket = cls.compute_bucket(timestamp)
        cleaned_lower = cleaned.lower()

        qr_grace_buckets = cls.QR_GRACE_BUCKETS + (1 if extra_qr_grace else 0)
        max_offset = max(qr_grace_buckets, cls.PIN_GRACE_BUCKETS)
        for offset in range(max_offset + 1):
            b = curr_bucket - offset
            if b < 0:
                continue
            expected_token, expected_pin = cls.generate_token_and_pin(session, bucket=b)
            if offset <= qr_grace_buckets and hmac.compare_digest(
                cleaned_lower, expected_token
            ):
                return True, AttendanceRecord.CheckInMethod.QR_SCAN
            if offset <= cls.PIN_GRACE_BUCKETS and hmac.compare_digest(
                cleaned, expected_pin
            ):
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
