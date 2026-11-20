import re

from classroom.services.errors import ValidationProblemError

_LETTER_RE = re.compile(r"[A-Za-z\u05D0-\u05EA]")
_NAME_WORD_RE = re.compile(
    r"^[A-Za-z\u05D0-\u05EA]+(?:[-'\u2019\u05F3\u05BE][A-Za-z\u05D0-\u05EA]+)*$"
)


class StudentIdentityValidator:
    """Shared Israeli ID (Teudat Zehut) and Full Name validator."""

    @staticmethod
    def normalize_id_for_lookup(student_id: str) -> str:
        raw = str(student_id or "").strip()
        if raw.isdigit() and 1 <= len(raw) <= 9:
            return raw.zfill(9)
        return raw

    @staticmethod
    def validate_israeli_id(student_id: str) -> str:
        raw = str(student_id or "").strip()
        if not raw:
            raise ValidationProblemError("Student ID is required.")
        if not raw.isdigit() or len(raw) > 9:
            raise ValidationProblemError(
                "Invalid Israeli ID: enter digits only (up to 9 digits)."
            )
        padded = raw.zfill(9)
        if int(padded) == 0:
            raise ValidationProblemError(
                "Invalid Israeli ID: ID number cannot be all zeros."
            )
        total = 0
        for idx, ch in enumerate(padded):
            val = int(ch) * (1 if idx % 2 == 0 else 2)
            if val > 9:
                val -= 9
            total += val
        if total % 10 != 0:
            raise ValidationProblemError(
                f"Invalid Israeli ID checksum for '{raw}'. Please check the 9-digit ID number."
            )
        return padded

    @staticmethod
    def validate_full_name(full_name: str) -> str:
        cleaned = " ".join(str(full_name or "").strip().split())
        if not cleaned:
            raise ValidationProblemError("Full Name is required.")
        words = cleaned.split(" ")
        if len(words) < 2:
            raise ValidationProblemError(
                "Invalid Full Name: enter both first and last name (at least 2 words)."
            )
        for word in words:
            if not _NAME_WORD_RE.match(word) or len(_LETTER_RE.findall(word)) < 2:
                raise ValidationProblemError(
                    "Invalid Full Name: each word must contain at least 2 Hebrew or English letters (hyphens/apostrophes allowed; no digits or symbols)."
                )
        return cleaned

    @classmethod
    def validate_id_and_name(
        cls, student_id: str, full_name: str
    ) -> tuple[str, str]:
        return (
            cls.validate_israeli_id(student_id),
            cls.validate_full_name(full_name),
        )
