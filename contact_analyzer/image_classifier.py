from pathlib import Path
from typing import Optional

from PIL import Image
from transformers import pipeline


class ModelingImageClassifier:
    """
    Zero-shot image classifier tuned for "modeling relevance" heuristics.
    Uses CLIP-like classifiers from Hugging Face.
    """

    def __init__(self, model_id: str) -> None:
        lowered = model_id.lower()
        if "z-image" in lowered:
            raise ValueError(
                "Z-Image on Hugging Face is a diffusion image-generation model, not "
                "an image-classification checkpoint. Use a zero-shot classifier "
                "model id such as 'openai/clip-vit-base-patch32'."
            )
        self._device = self._select_device()
        self._classifier = pipeline(
            task="zero-shot-image-classification",
            model=model_id,
        )
        if self._device != "cpu":
            try:
                self._classifier.model.to(self._device)
            except Exception:
                # If backend/device move is unsupported, continue on CPU.
                self._device = "cpu"
        self._labels = [
            "fashion model portrait",
            "professional portrait",
            "casual selfie",
            "non-person image",
        ]

    def _select_device(self) -> str:
        # Keep runtime stable on macOS: use MPS when available, otherwise CPU.
        try:
            import torch
        except ImportError:
            return "cpu"
        if getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
            return "mps"
        return "cpu"

    def classify_photo(self, photo_path: Path) -> Optional[float]:
        if not photo_path.exists():
            return None

        with Image.open(photo_path) as image:
            rgb_image = image.convert("RGB")
            outputs = self._classifier(
                images=rgb_image,
                candidate_labels=self._labels,
                hypothesis_template="This is a photo of {}.",
            )

        if not outputs:
            return None

        # Score is probability of the best "modeling-like" classes.
        best_modeling = 0.0
        for item in outputs:
            label = str(item.get("label", "")).lower()
            score = float(item.get("score", 0.0))
            if label in {"fashion model portrait", "professional portrait"}:
                best_modeling = max(best_modeling, score)
        return best_modeling
