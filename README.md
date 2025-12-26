# Migrate Mela Recipes to Mealie

Python script to convert `.melarecipe` / `.melarecipes` exports from Mela into Mealie recipes using the JSON-LD importer, then patch missing fields, create/assign categories, and upload images.

## Requirements
- Python 3.13+
- Install deps: `pip install -r requirements.txt`

## Setup
```bash
python -m venv .venv
source .venv/bin/activate  # or .venv\\Scripts\\activate on Windows
pip install -r requirements.txt
```

## Usage
```bash
python main.py path/to/Recipes.melarecipes \
  --base-url https://mealie.example.com \
  --token YOUR_MEALIE_TOKEN
```

Flags:
- `--token` provide an API token; if omitted, you'll be prompted for username/password.
- `--dry-run` only print the schema payload without api-calls.
- `--skip-existing` avoid creating recipes when a name match already exists.
- `--include-tags` let the importer create tags from the schema payload (categories are still handled separately).
- `--image-ext jpg|png` fallback extension when Mela images lack type metadata.
- `--tags tag1 tag2` add custom tags to every import (also sent as schema keywords).

Debug helper:
- `scripts/run_import_debug.py` can import a recipe, fetch it via the Mealie API, print instruction titles/text, and optionally delete it again. Run with your base URL/token and an optional `--keep` to retain the imported record.

## Behavior
- Reads `.melarecipe` JSON or `.melarecipes` zip of many recipes.
- Builds Schema.org Recipe JSON-LD (maps Mela fields to `name`, `description`, `recipeYield`, times, categories, ingredients, instructions, notes, nutrition).
- Imports via `POST /api/recipes/create/html-or-json`.
- Ensures Mealie categories exist (creates missing) and assigns them via `/api/recipes/bulk-actions/categorize`.
- Patches the created recipe for other fields (ingredients/instructions/notes/times) and uploads images to `/api/recipes/{slug}/image`. Patch payload uses Mealie’s camelCase keys.
- API errors surface the response text to make debugging easier; warnings are printed but the run continues where possible.

## Notes & resilience
- Time strings are best-effort converted to ISO 8601 (`PT30M`, `PT1H20M`); unparseable values are kept as-is.
- Section headings (`#`) in ingredients/instructions are preserved as titles on the first step of that section. Subheadings (`##`+) are prefixed to the next step’s text.
- Images are uploaded after import.
- Category assignment is explicit; tags are only created if `--include-tags` is set.
