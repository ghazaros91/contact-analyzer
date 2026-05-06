import json
import math
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Optional


MODELING_KEYWORDS = {
    "model",
    "modelling",
    "modeling",
    "fashion",
    "photomodel",
    "catwalk",
    "beauty",
    "actress",
    "actor",
    "casting",
    "portfolio",
    "runway",
    "lookbook",
    "influencer",
}


NEGATIVE_KEYWORDS = {
    "crypto",
    "invest",
    "marketing",
    "trading",
    "agency",
    "builder",
    "developer",
    "coach",
    "therapist",
    "realtor",
}

FEMALE_KEYWORDS = {
    "she/her",
    "she",
    "her",
    "girl",
    "woman",
    "female",
    "lady",
    "actress",
    "model girl",
}

FEMALE_NAME_HINTS = {
    "anna",
    "anastasia",
    "angelina",
    "daria",
    "darya",
    "diana",
    "elena",
    "eva",
    "irina",
    "julia",
    "juliana",
    "karina",
    "katya",
    "lena",
    "liana",
    "lila",
    "liza",
    "maria",
    "marina",
    "mila",
    "natalia",
    "nina",
    "olga",
    "polina",
    "sofia",
    "sveta",
    "tatiana",
    "vera",
    "vika",
    "victoria",
    "yulia",
}

MALE_NAME_HINTS = {
    "alex",
    "andrey",
    "anton",
    "artem",
    "daniil",
    "denis",
    "dima",
    "dmitry",
    "egor",
    "ilya",
    "ivan",
    "kirill",
    "maksim",
    "maxim",
    "mikhail",
    "nikita",
    "oleg",
    "pavel",
    "roman",
    "sergey",
    "stanislav",
    "vadim",
    "viktor",
}

MALE_KEYWORDS = {
    "he/him",
    "he",
    "him",
    "boy",
    "man",
    "male",
    "gentleman",
    "actor",
}

AGE_EXPLICIT_PATTERNS = (
    re.compile(r"\b(?:age|yo|y/o|years?\s*old)\s*[:\-]?\s*(\d{2})\b", re.IGNORECASE),
    re.compile(r"\b(\d{2})\s*(?:yo|y/o|years?\s*old|лет)\b", re.IGNORECASE),
)

AGE_YEAR_PATTERN = re.compile(r"\b(19\d{2}|20\d{2})\b")
AGE_TWO_DIGIT_PATTERN = re.compile(r"(?<!\d)(\d{2})(?!\d)")

CURRENT_YEAR = datetime.now().year
MAX_ALLOWED_AGE = 32
WHITELIST_GROUPS_IN_COMMON_MIN = 9


@dataclass(frozen=True)
class ContactRecord:
    user_id: int
    username: Optional[str]
    about: Optional[str]
    groups_in_common_count: int
    photo_path: Optional[Path]
    photo_file_size_bytes: Optional[int]
    photo_width: Optional[int]
    photo_height: Optional[int]


@dataclass(frozen=True)
class ScoredContact:
    record: ContactRecord
    score: int
    image_modeling_score: Optional[float] = None


def _read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        raise RuntimeError(f"Expected file does not exist: {path}")

    rows: list[dict] = []
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        rows.append(json.loads(line))
    return rows


def _extract_jpeg_size(path: Path) -> tuple[Optional[int], Optional[int]]:
    """
    Lightweight JPEG dimension parser using only stdlib.
    Returns (width, height) or (None, None) when unknown.
    """
    if not path.exists():
        return None, None

    data = path.read_bytes()
    if len(data) < 4 or data[:2] != b"\xff\xd8":
        return None, None

    i = 2
    while i + 9 < len(data):
        if data[i] != 0xFF:
            i += 1
            continue
        marker = data[i + 1]
        i += 2

        if marker in {0xD8, 0xD9}:
            continue
        if i + 1 >= len(data):
            break

        segment_length = (data[i] << 8) + data[i + 1]
        if segment_length < 2 or i + segment_length > len(data):
            break

        # SOF0/SOF2 markers carry dimensions.
        if marker in {0xC0, 0xC2} and segment_length >= 7:
            if i + 6 >= len(data):
                break
            height = (data[i + 3] << 8) + data[i + 4]
            width = (data[i + 5] << 8) + data[i + 6]
            return width, height

        i += segment_length

    return None, None


def _normalize_text(value: Optional[str]) -> str:
    return (value or "").lower().strip()


def _count_keyword_hits(text: str, keywords: set[str]) -> int:
    return sum(1 for word in keywords if word in text)


def _extract_username_tokens(username_text: str) -> list[str]:
    return [
        token
        for token in re.split(r"[^a-z]+", username_text)
        if len(token) >= 3
    ]


def _infer_gender(username_text: str, about_text: str) -> str:
    """
    Infer profile gender from bio text and username hints.
    Returns one of: female, male, unknown.
    """
    combined_text = f"{username_text} {about_text}".strip()
    female_keyword_hits = _count_keyword_hits(combined_text, FEMALE_KEYWORDS)
    male_keyword_hits = _count_keyword_hits(combined_text, MALE_KEYWORDS)

    if female_keyword_hits > male_keyword_hits and female_keyword_hits > 0:
        return "female"
    if male_keyword_hits > female_keyword_hits and male_keyword_hits > 0:
        return "male"

    username_tokens = _extract_username_tokens(username_text)
    if any(hint in token for hint in FEMALE_NAME_HINTS for token in username_tokens):
        return "female"
    if any(hint in token for hint in MALE_NAME_HINTS for token in username_tokens):
        return "male"
    return "unknown"


def _score_gender_priority(username_text: str, about_text: str) -> int:
    """
    Add a modest priority shift based on inferred gender.
    Female profiles are prioritized for this specific targeting use case.
    """
    inferred_gender = _infer_gender(username_text, about_text)
    if inferred_gender == "female":
        return 3
    if inferred_gender == "male":
        return 1
    return 0


def _score_groups_in_common(groups_in_common_count: int) -> int:
    """
    Higher shared-group overlap is a useful trust/relevance proxy.
    Use a capped, monotonic boost so this feature helps but does not dominate.
    """
    if groups_in_common_count <= 0:
        return 0
    if groups_in_common_count >= 7:
        return 4
    if groups_in_common_count >= 5:
        return 3
    if groups_in_common_count >= 3:
        return 2
    return 1


def _extract_candidate_ages(username_text: str, about_text: str) -> list[int]:
    ages: list[int] = []
    combined_text = f"{username_text} {about_text}".strip()
    if not combined_text:
        return ages

    for pattern in AGE_EXPLICIT_PATTERNS:
        for raw_age in pattern.findall(combined_text):
            try:
                age = int(raw_age)
            except ValueError:
                continue
            if 13 <= age <= 75:
                ages.append(age)

    for raw_year in AGE_YEAR_PATTERN.findall(combined_text):
        try:
            year = int(raw_year)
        except ValueError:
            continue
        age = CURRENT_YEAR - year
        if 13 <= age <= 75:
            ages.append(age)

    # Username suffixes often contain birth-year shorthand (e.g. anna04).
    for raw_two_digit in AGE_TWO_DIGIT_PATTERN.findall(username_text):
        try:
            yy = int(raw_two_digit)
        except ValueError:
            continue
        full_year = 2000 + yy if yy <= (CURRENT_YEAR % 100) else 1900 + yy
        age = CURRENT_YEAR - full_year
        if 13 <= age <= 75:
            ages.append(age)

    return ages


def _score_age_priority(username_text: str, about_text: str) -> int:
    """
    Prefer typical modeling-age ranges with a modest impact on ranking.
    """
    candidate_ages = _extract_candidate_ages(username_text, about_text)
    if not candidate_ages:
        return 0

    age = min(candidate_ages)
    if age < 18:
        return -6
    if age <= 20:
        return 2
    if age <= 28:
        return 3
    if age <= 33:
        return 1
    if age <= 38:
        return 0
    return -2


def _is_age_allowed(username_text: str, about_text: str) -> bool:
    """
    Keep contacts when age is unknown or inferred to be <= MAX_ALLOWED_AGE.
    """
    candidate_ages = _extract_candidate_ages(username_text, about_text)
    if not candidate_ages:
        return True
    return min(candidate_ages) <= MAX_ALLOWED_AGE


def _estimate_name_entropy(username_text: str) -> float:
    """
    Shannon entropy over username characters (without separators).
    Lower values indicate repetitive patterns; higher values indicate randomness.
    """
    cleaned = re.sub(r"[^a-z0-9]", "", username_text)
    if not cleaned:
        return 0.0

    counts: dict[str, int] = {}
    for char in cleaned:
        counts[char] = counts.get(char, 0) + 1

    total = len(cleaned)
    entropy = 0.0
    for count in counts.values():
        p = count / total
        entropy -= p * math.log2(p)
    return entropy


def _score_username_entropy(username_text: str) -> int:
    """
    Penalize usernames that look like gibberish (too random or too repetitive).
    This helps suppress handles like keyboard-smash/random-token usernames.
    """
    cleaned = re.sub(r"[^a-z0-9]", "", username_text)
    if len(cleaned) < 6:
        return 0

    entropy = _estimate_name_entropy(username_text)

    # Very low entropy on longer strings is often repetitive gibberish.
    if len(cleaned) >= 8 and entropy <= 1.45:
        return -6

    # Very high entropy suggests random-like handles rather than names.
    if entropy >= 3.55:
        return -5

    # Slightly random-ish usernames get a smaller penalty.
    if entropy >= 3.30:
        return -2

    return 0


def _is_gibberish_username(username_text: str) -> bool:
    """
    Hard-filter usernames that look machine-generated or keyboard-smashed.
    """
    cleaned = re.sub(r"[^a-z0-9]", "", username_text)
    if len(cleaned) < 6:
        return False

    entropy = _estimate_name_entropy(username_text)
    digit_count = sum(1 for char in cleaned if char.isdigit())
    digit_ratio = digit_count / len(cleaned)

    if len(cleaned) >= 8 and entropy <= 1.45:
        return True
    if entropy >= 3.55:
        return True
    if len(cleaned) >= 8 and digit_ratio >= 0.45:
        return True
    if re.search(r"(.)\1{4,}", cleaned):
        return True
    return False


def _is_whitelisted(record: ContactRecord) -> bool:
    """
    Allow explicit include overrides for strong relationship signals.
    """
    return record.groups_in_common_count > WHITELIST_GROUPS_IN_COMMON_MIN


def _score_contact(record: ContactRecord, image_modeling_score: Optional[float] = None) -> int:
    score = 0

    username_text = _normalize_text(record.username)
    about_text = _normalize_text(record.about)
    combined_text = f"{username_text} {about_text}".strip()

    if not combined_text:
        score -= 1
    else:
        score += _count_keyword_hits(combined_text, MODELING_KEYWORDS) * 3
        score -= _count_keyword_hits(combined_text, NEGATIVE_KEYWORDS) * 2
        score += _score_gender_priority(username_text, about_text)
        score += _score_username_entropy(username_text)

    if record.photo_path and record.photo_path.exists():
        score += 1

    if record.photo_file_size_bytes:
        if record.photo_file_size_bytes >= 45_000:
            score += 1
        if record.photo_file_size_bytes >= 100_000:
            score += 1

    if record.photo_width and record.photo_height:
        if record.photo_width >= 700 and record.photo_height >= 900:
            score += 1
        # Portrait orientation is a useful proxy for profile/modeling photos.
        if record.photo_height > record.photo_width:
            score += 1

    if image_modeling_score is not None:
        if image_modeling_score >= 0.72:
            score += 4
        elif image_modeling_score >= 0.58:
            score += 2
        elif image_modeling_score <= 0.20:
            score -= 2

    score += _score_age_priority(username_text, about_text)
    score += _score_groups_in_common(record.groups_in_common_count)

    return score


def _build_contact_records(analysis_dir: Path) -> list[ContactRecord]:
    bios_rows = _read_jsonl(analysis_dir / "bios.jsonl")
    photos_rows = _read_jsonl(analysis_dir / "photos.jsonl")

    bios_by_user: dict[int, dict] = {}
    for row in bios_rows:
        user_id = int(row["user_id"])
        bios_by_user[user_id] = row

    photos_by_user: dict[int, dict] = {}
    for row in photos_rows:
        if not row.get("success"):
            continue
        user_id = int(row["user_id"])
        photos_by_user[user_id] = row

    records: list[ContactRecord] = []
    all_user_ids = sorted(set(bios_by_user) | set(photos_by_user))
    for user_id in all_user_ids:
        bio = bios_by_user.get(user_id, {})
        photo = photos_by_user.get(user_id, {})
        raw_photo_path = photo.get("photo_path")
        photo_path = Path(raw_photo_path) if raw_photo_path else None
        width, height = _extract_jpeg_size(photo_path) if photo_path else (None, None)

        records.append(
            ContactRecord(
                user_id=user_id,
                username=bio.get("username") or photo.get("username"),
                about=bio.get("about"),
                groups_in_common_count=max(int(bio.get("common_chats_count", 0) or 0), 0),
                photo_path=photo_path,
                photo_file_size_bytes=photo.get("photo_file_size_bytes"),
                photo_width=width,
                photo_height=height,
            )
        )

    return records


def analyze_and_write_contacts(
    analysis_dir: Path,
    output_file: Path,
    min_score: int = 3,
    use_image_classification: bool = False,
    image_model_id: str = "openai/clip-vit-base-patch32",
    top_k: Optional[int] = 500,
) -> list[ScoredContact]:
    records = _build_contact_records(analysis_dir)
    image_scores: dict[int, float] = {}
    if use_image_classification:
        from .image_classifier import ModelingImageClassifier

        classifier = ModelingImageClassifier(model_id=image_model_id)
        for record in records:
            if not record.photo_path:
                continue
            score = classifier.classify_photo(record.photo_path)
            if score is not None:
                image_scores[record.user_id] = score

    scored: list[ScoredContact] = []
    for record in records:
        image_score = image_scores.get(record.user_id)
        username_text = _normalize_text(record.username)
        about_text = _normalize_text(record.about)
        is_whitelisted = _is_whitelisted(record)

        if not is_whitelisted and not _is_age_allowed(username_text, about_text):
            continue
        if not is_whitelisted and _is_gibberish_username(username_text):
            continue

        scored.append(
            ScoredContact(
                record=record,
                score=_score_contact(record, image_score),
                image_modeling_score=image_score,
            )
        )
    filtered = [
        item
        for item in scored
        if item.score >= min_score or _is_whitelisted(item.record)
    ]
    filtered.sort(key=lambda item: item.score, reverse=True)
    selected = filtered[:top_k] if top_k is not None else filtered

    lines: list[str] = []
    for item in selected:
        username = (item.record.username or "").strip()
        if username:
            username = username if username.startswith("@") else f"@{username}"
            lines.append(username)
        else:
            lines.append(str(item.record.user_id))

    output_file.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    return selected
