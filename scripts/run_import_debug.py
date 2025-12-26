#!/usr/bin/env python3
"""Import a .melarecipe, inspect it via the Mealie API, then delete it.

Usage:
  uv run scripts/run_import_debug.py
    --recipe-file ./path_to_file/recipe.melarecipe
    --base-url https://mealie.example.com
    --token <TOKEN>
"""

import argparse
import subprocess
import sys
from pathlib import Path
from typing import Optional, Tuple

# Ensure project root is on sys.path when running via `uv run`.
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mela_mealie.mela_loader import load_mela_file, normalize_mela
from mela_mealie.mealie_client import MealieClient

# TODO: Remove defaults
def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Import a recipe, debug it via API, then delete it.")
    parser.add_argument(
        "--recipe-file",
        type=Path,
        required=True,
        help="Path to .melarecipe file to import.",
    )
    parser.add_argument(
        "--base-url",
        required=True,
        help="Mealie base URL",
    )
    parser.add_argument(
        "--token",
        required=True,
        help="Mealie API token",
    )
    parser.add_argument(
        "--skip-import",
        action="store_true",
        help="Skip running the import (useful if the recipe already exists).",
    )
    parser.add_argument(
        "--keep",
        action="store_true",
        help="Do not delete the recipe after debugging.",
    )
    return parser.parse_args()


def read_title(recipe_path: Path) -> str:
    mela = load_mela_file(recipe_path)[0]
    normalized = normalize_mela(mela)
    return normalized["title"] or "untitled"


def run_import(recipe_path: Path, base_url: str, token: str) -> None:
    cmd = [
        "uv",
        "run",
        "main.py",
        str(recipe_path),
        "--base-url",
        base_url,
        "--token",
        token,
    ]
    subprocess.run(cmd, check=True)


def fetch_recipe(client: MealieClient, title: str, slug: Optional[str] = None) -> Tuple[str, dict]:
    if not slug:
        slug = client.search_recipe(title)
    if not slug:
        raise RuntimeError(f"Could not find recipe with title '{title}'")
    recipe = client.get_recipe(slug)
    return slug, recipe


def print_instruction_debug(recipe: dict) -> None:
    steps = recipe.get("recipe_instructions") or recipe.get("recipeInstructions") or []
    print(f"Fetched {len(steps)} instruction steps")
    for idx, step in enumerate(steps, 1):
        title = step.get("title") or step.get("name") or ""
        text = step.get("text") or ""
        preview = text if len(text) <= 200 else text[:200] + "..."
        print(f"{idx:02d}. title={title!r} text={preview!r}")


def main() -> int:
    args = parse_args()
    recipe_file = args.recipe_file.resolve()
    if not recipe_file.exists():
        raise SystemExit(f"Recipe file not found: {recipe_file}")

    title = read_title(recipe_file)

    if not args.skip_import:
        print(f"Importing '{title}' from {recipe_file}...")
        run_import(recipe_file, args.base_url, args.token)

    client = MealieClient(base_url=args.base_url, token=args.token)
    slug, recipe = fetch_recipe(client, title)
    print(f"Fetched recipe '{title}' as slug '{slug}'")
    print_instruction_debug(recipe)

    if args.keep:
        print("Keeping recipe; skipping delete.")
        return 0

    print(f"Deleting recipe slug '{slug}'...")
    client.delete_recipe(slug)
    print("Deleted.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
