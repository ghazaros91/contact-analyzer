import argparse
from pathlib import Path

from contact_analyzer import analyze_and_write_contacts


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Analyze scraped contact bios/photos and export modeling-relevant contacts.",
    )
    parser.add_argument(
        "--analysis-dir",
        default=".data/analysis",
        help="Path to analysis directory containing bios.jsonl and photos.jsonl.",
    )
    parser.add_argument(
        "--output-file",
        default="contacts_analyzed.txt",
        help="Path to output contacts file.",
    )
    parser.add_argument(
        "--min-score",
        type=int,
        default=3,
        help="Minimum relevance score required to include a contact.",
    )
    parser.add_argument(
        "--use-image-classification",
        action="store_true",
        help=(
            "Enable Hugging Face zero-shot image classification for photo relevance "
            "scoring."
        ),
    )
    parser.add_argument(
        "--hf-image-model-id",
        default="openai/clip-vit-base-patch32",
        help=(
            "Hugging Face model id for zero-shot image classification. "
            "Example: openai/clip-vit-base-patch32"
        ),
    )
    parser.add_argument(
        "--top-k",
        type=int,
        default=500,
        help="Maximum number of highest-scoring contacts to write to output.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    analysis_dir = Path(args.analysis_dir)
    output_file = Path(args.output_file)
    filtered = analyze_and_write_contacts(
        analysis_dir=analysis_dir,
        output_file=output_file,
        min_score=args.min_score,
        use_image_classification=args.use_image_classification,
        image_model_id=args.hf_image_model_id,
        top_k=args.top_k,
    )
    print(f"Analyzed contacts from {analysis_dir}")
    print(f"Selected {len(filtered)} modeling-relevant contacts")
    print(f"Wrote output to {output_file}")


if __name__ == "__main__":
    main()
