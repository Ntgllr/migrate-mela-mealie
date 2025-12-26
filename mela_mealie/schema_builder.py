import base64
import re
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from .mela_loader import normalize_mela

try:
    import imghdr
except ModuleNotFoundError:  # pragma: no cover - fallback for minimal runtimes
    imghdr = None


DURATION_PATTERN = re.compile(
    r"(?:(?P<hours>\d+)\s*(?:h|hr|hrs|hour|hours))?"
    r"\s*"
    r"(?:(?P<minutes>\d+)\s*(?:m|min|mins|minute|minutes))?",
    re.IGNORECASE,
)


@dataclass
class BuiltRecipe:
    """Outputs used by the migration pipeline."""

    schema_recipe: dict
    mealie_patch: dict
    images: List[Tuple[bytes, str]]
    title: str
    identifier: str


def parse_duration(text: str) -> str:
    """Convert loose time text to ISO 8601 duration if we can."""
    if not text:
        return ""
    match = DURATION_PATTERN.search(text)
    if not match:
        return text

    hours = int(match.group("hours") or 0)
    minutes = int(match.group("minutes") or 0)
    if hours == 0 and minutes == 0:
        return text
    out = "PT"
    if hours:
        out += f"{hours}H"
    if minutes:
        out += f"{minutes}M"
    return out


def _split_lines(block: str) -> List[str]:
    return [line.strip() for line in block.splitlines() if line.strip()]


def _extract_sections(lines: List[str]) -> List[Tuple[Optional[str], str]]:
    """Return list of (section, content_line). Section can be None.

    Emits a marker entry with empty content to indicate a heading boundary.
    """
    section = None
    out: List[Tuple[Optional[str], str]] = []
    for line in lines:
        if line.startswith("#"):
            section = line.lstrip("# ").strip() or None
            # store a marker line so we can recreate empty section steps
            out.append((section, ""))  # empty content signals heading
            continue
        out.append((section, line))
    return out


def _extract_sections_no_markers(lines: List[str]) -> List[Tuple[Optional[str], str]]:
    """Return (section, content) without emitting separate heading markers."""
    section = None
    out: List[Tuple[Optional[str], str]] = []
    for line in lines:
        if line.startswith("#"):
            section = line.lstrip("# ").strip() or None
            continue
        out.append((section, line))
    return out


def _parse_instruction_steps(text: str) -> List[dict]:
    """Parse instruction text with headings.

    - H1 (`#`) sets the section title for subsequent steps (only the first step in that section gets the title).
    - H2+ (`##` and deeper) are prepended to the next step's text.
    - Non-heading lines become steps; current H1 (if any) is stored in `title` on the first step only.
    """
    lines = _split_lines(text)
    current_section: Optional[str] = None
    title_used = False
    pending_prefix = ""
    steps: List[dict] = []
    for line in lines:
        m = re.match(r"^(#+)\s*(.*)$", line)
        if m:
            level = len(m.group(1))
            content = m.group(2).strip()
            if level == 1:
                current_section = content
                title_used = False
                pending_prefix = ""
            else:
                # Keep sub-headings inline with the following step, separated by a newline
                pending_prefix += f"{'#'*level} {content}\n\n"
            continue

        full_text = pending_prefix + line
        pending_prefix = ""
        entry = {
            "text": full_text,
            "title": current_section if (current_section and not title_used) else "",
        }
        if current_section and not title_used:
            title_used = True
        steps.append(entry)

    # If we ended with only a heading and no content, drop it instead of emitting a blank step.

    return steps


def _build_ingredient_payload(ingredients_text: str) -> List[dict]:
    lines = _split_lines(ingredients_text)
    pairs = _extract_sections(lines)
    payload: List[dict] = []
    for section, line in pairs:
        if line == "":
            payload.append({"title": section or ""})
            continue
        entry = {"display": line}
        if section:
            entry["title"] = section
        payload.append(entry)
    return payload


def _build_instruction_payload(instructions_text: str) -> List[dict]:
    steps = _parse_instruction_steps(instructions_text)
    # Mealie expects summary/ingredientReferences keys even if empty.
    return [
        {
            "title": step.get("title", "") or "",
            "text": step.get("text", "") or "",
            "summary": "",
            "ingredientReferences": [],
        }
        for step in steps
    ]


def _slugify(text: str) -> str:
    text = text.lower()
    text = re.sub(r"[^a-z0-9]+", "-", text)
    text = re.sub(r"-+", "-", text).strip("-")
    return text or "category"


def _schema_instructions(instructions_text: str) -> List[dict]:
    out: List[dict] = []
    for step in _parse_instruction_steps(instructions_text):
        howto = {"@type": "HowToStep", "text": step["text"]}
        if step.get("title"):
            howto["name"] = step["title"]
        out.append(howto)
    return out


def _guess_image_ext(data: bytes, default_ext: str) -> str:
    """Lightweight signature sniffing to guess image extension.

    Uses common magic bytes instead of `imghdr` to avoid its deprecation.
    """
    sig = data[:12]
    if sig.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if sig.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if sig.startswith((b"GIF87a", b"GIF89a")):
        return "gif"
    if sig.startswith(b"BM"):
        return "bmp"
    if sig.startswith((b"II*\x00", b"MM\x00*")):
        return "tiff"
    if sig.startswith(b"\x00\x00\x01\x00"):
        return "ico"
    if sig.startswith(b"RIFF") and sig[8:12] == b"WEBP":
        return "webp"
    return default_ext


def _image_tuples(base64_images: List[str], default_ext: str) -> List[Tuple[bytes, str]]:
    images: List[Tuple[bytes, str]] = []
    for b64 in base64_images:
        try:
            data = base64.b64decode(b64, validate=True)
        except Exception:
            continue
        guessed = _guess_image_ext(data, default_ext)
        images.append((data, guessed))
    return images


def build_from_mela(raw: dict, default_image_ext: str = "png", extra_tags: Optional[List[str]] = None) -> BuiltRecipe:
    m = normalize_mela(raw) if "source_path" not in raw else raw
    name = m["title"] or m["id"] or "untitled"
    extra_tags = extra_tags or []

    ing_lines = _split_lines(m["ingredients"])
    ing_pairs = _extract_sections(ing_lines)
    instruction_steps = _build_instruction_payload(m["instructions"])

    schema_recipe: Dict[str, object] = {
        "@context": "https://schema.org",
        "@type": "Recipe",
        "name": name,
        "description": m["text"] or None,
        "recipeYield": m["yield"] or None,
        "prepTime": parse_duration(m["prepTime"]),
        "cookTime": parse_duration(m["cookTime"]),
        "totalTime": parse_duration(m["totalTime"]),
        "recipeCategory": m["categories"] or None,
        "recipeIngredient": [line for _, line in ing_pairs if line],
        "recipeInstructions": _schema_instructions(m["instructions"]),
        "url": m["link"] or None,
    }

    if m["nutrition"]:
        schema_recipe["nutrition"] = {
            "@type": "NutritionInformation",
            "text": m["nutrition"],
        }
    if m["id"]:
        schema_recipe["identifier"] = m["id"]
    if m["notes"]:
        schema_recipe["comment"] = [{"@type": "Comment", "text": m["notes"]}]
    if extra_tags:
        schema_recipe["keywords"] = extra_tags

    images = _image_tuples(m["images"], default_image_ext)

    mealie_patch = {
        "name": name,
        # Mealie patch endpoint expects camelCase keys similar to its models.
        "recipeCategory": [{"name": c, "slug": _slugify(c)} for c in m["categories"]],
        "recipeInstructions": instruction_steps,
        "recipeYield": m["yield"] or None,
        "prepTime": m["prepTime"] or None,
        "cookTime": m["cookTime"] or None,
        "totalTime": m["totalTime"] or None,
        "notes": [{"title": "Notes", "text": m["notes"]}] if m["notes"] else [],
        "orgURL": m["link"] or None,
        "description": m["text"] or "",
    }

    return BuiltRecipe(
        schema_recipe=schema_recipe,
        mealie_patch=mealie_patch,
        images=images,
        title=name,
        identifier=m["id"],
    )
