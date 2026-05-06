import json
from dataclasses import dataclass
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


@dataclass(frozen=True)
class ContactRecord:
    user_id: int
    username: Optional[str]
    about: Optional[str]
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
        scored.append(
            ScoredContact(
                record=record,
                score=_score_contact(record, image_score),
                image_modeling_score=image_score,
            )
        )
    filtered = [item for item in scored if item.score >= min_score]
    filtered.sort(key=lambda item: item.score, reverse=True)

    lines: list[str] = []
    for item in filtered:
        username = (item.record.username or "").strip()
        if username:
            username = username if username.startswith("@") else f"@{username}"
            lines.append(username)
        else:
            lines.append(str(item.record.user_id))

    output_file.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    return filtered
