import json
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, List, Optional


@dataclass
class MelaRecipe:
    """Container for a single Mela recipe record."""

    source: Path
    data: dict


def load_mela_file(path: Path) -> List[MelaRecipe]:
    """Load one .melarecipe or .melarecipes file."""
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(path)

    if path.suffix == ".melarecipes":
        return list(_load_zip(path))
    if path.suffix == ".melarecipe":
        return [_load_single(path)]

    raise ValueError(f"Unsupported file type: {path}")


def _load_single(path: Path) -> MelaRecipe:
    data = json.loads(path.read_text(encoding="utf-8"))
    return MelaRecipe(source=path, data=data)


def _load_zip(path: Path) -> Iterable[MelaRecipe]:
    with zipfile.ZipFile(path, "r") as zf:
        for name in zf.namelist():
            if not name.endswith(".melarecipe"):
                continue
            with zf.open(name) as fp:
                data = json.loads(fp.read().decode("utf-8"))
                yield MelaRecipe(source=Path(name), data=data)


def coerce_str(val: Optional[str]) -> str:
    if val is None:
        return ""
    return str(val).strip()


def normalize_mela(recipe: MelaRecipe) -> dict:
    """Return a normalized, trimmed copy of raw Mela data."""
    raw = recipe.data.copy()
    return {
        "id": coerce_str(raw.get("id")),
        "title": coerce_str(raw.get("title")),
        "text": coerce_str(raw.get("text")),
        "images": raw.get("images") or [],
        "categories": raw.get("categories") or [],
        "yield": coerce_str(raw.get("yield")),
        "prepTime": coerce_str(raw.get("prepTime")),
        "cookTime": coerce_str(raw.get("cookTime")),
        "totalTime": coerce_str(raw.get("totalTime")),
        "ingredients": coerce_str(raw.get("ingredients")),
        "instructions": coerce_str(raw.get("instructions")),
        "notes": coerce_str(raw.get("notes")),
        "nutrition": coerce_str(raw.get("nutrition")),
        "link": coerce_str(raw.get("link")),
        "source_path": recipe.source,
    }
