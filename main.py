import argparse
import json
import getpass
import sys
from pathlib import Path
from typing import List, Optional, Tuple

from mela_mealie.mela_loader import MelaRecipe, load_mela_file, normalize_mela
from mela_mealie.mealie_client import MealieClient
from mela_mealie.schema_builder import BuiltRecipe, build_from_mela


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Migrate Mela recipes into Mealie.")
    parser.add_argument("input", type=Path, help=".melarecipe or .melarecipes file")
    parser.add_argument("--base-url", required=True, help="Mealie base URL, e.g. https://example.com")
    parser.add_argument("--token", help="Mealie API token (skips username/password prompt)")
    parser.add_argument("--image-ext", default="png", help="Default image extension for base64 blobs")
    parser.add_argument("--dry-run", action="store_true", help="Only print what would be sent")
    parser.add_argument("--skip-existing", action="store_true", help="Skip recipes that already exist by title match")
    parser.add_argument("--include-tags", action="store_true", help="Let Mealie importer create tags from schema data")
    parser.add_argument(
        "--tags",
        nargs="*",
        default=[],
        help="Custom tags to assign to every imported recipe (e.g. mela-import).",
    )
    return parser.parse_args(argv)


def prompt_credentials() -> Tuple[str, str]:
    try:
        username = input("Mealie username: ").strip()
    except (EOFError, KeyboardInterrupt):
        raise RuntimeError("Username prompt cancelled.")
    try:
        password = getpass.getpass("Mealie password: ")
    except (EOFError, KeyboardInterrupt):
        raise RuntimeError("Password prompt cancelled.")
    return username, password


def _exc_detail(exc: Exception) -> str:
    """Return sanitized response text for HTTP errors."""
    resp = getattr(exc, "response", None)
    if resp is None:
        return ""
    try:
        text = resp.text or ""
        max_len = 500
        if len(text) > max_len:
            text = text[:max_len] + "...(truncated)"
        return f"[status={resp.status_code}] {text}"
    except Exception:
        return ""


def load_recipes(path: Path) -> List[MelaRecipe]:
    return load_mela_file(path)


def maybe_find_slug(client: MealieClient, title: str) -> Optional[str]:
    try:
        return client.search_recipe(title)
    except Exception:
        return None


def process_recipe(
    recipe: MelaRecipe,
    client: Optional[MealieClient],
    args: argparse.Namespace,
) -> None:
    normalized = normalize_mela(recipe)
    built: BuiltRecipe = build_from_mela(
        normalized,
        default_image_ext=args.image_ext,
        extra_tags=args.tags or [],
    )

    if args.dry_run:
        print(f"[DRY] Would migrate '{built.title}' from {normalized['source_path']}")
        print(json.dumps(built.schema_recipe, indent=2))
        return

    if client is None:
        raise RuntimeError("Client is required when not in dry-run mode")

    if args.skip_existing:
        existing_slug = maybe_find_slug(client, built.title)
        if existing_slug:
            print(f"Skipping existing recipe '{built.title}' (slug: {existing_slug})")
            return

    include_tags = args.include_tags or bool(args.tags)
    try:
        create_resp = client.create_from_schema(
            recipe=built.schema_recipe,
            source_url=normalized.get("link"),
            include_tags=include_tags,
        )
    except Exception as exc:
        detail = _exc_detail(exc)
        raise RuntimeError(f"Import failed for '{built.title}' from {normalized['source_path']}: {exc} {detail}") from exc

    slug = None
    if isinstance(create_resp, dict):
        slug = create_resp.get("slug") or create_resp.get("id")
    if not slug:
        slug = maybe_find_slug(client, built.title)
    if not slug:
        raise RuntimeError(f"Could not determine slug for created recipe '{built.title}'")

    # Ensure categories exist and are assigned.
    cat_cache = {}
    try:
        cat_cache = client.list_categories()
    except Exception:
        print("Warning: failed to list categories; continuing without category assignment.", file=sys.stderr)

    assigned_categories = []
    for cat in built.mealie_patch["recipeCategory"]:
        name = cat.get("name")
        if not name:
            continue
        existing = cat_cache.get(name)
        if existing:
            assigned_categories.append(existing)
            continue
        try:
            created = client.create_category(name)
            assigned_categories.append(created)
            cat_cache[name] = created
        except Exception as exc:
            print(f"Warning: failed to create category '{name}': {exc}", file=sys.stderr)

    if assigned_categories:
        try:
            client.assign_categories([slug], assigned_categories)
        except Exception as exc:
            print(f"Warning: failed to assign categories to {slug}: {exc}", file=sys.stderr)

    patch_payload = dict(built.mealie_patch)
    # Categories are assigned via bulk action above; avoid sending here to reduce errors.
    patch_payload.pop("recipeCategory", None)

    try:
        client.patch_recipe(slug, patch_payload)
    except Exception as exc:
        detail_text = _exc_detail(exc)
        print(
            f"Warning: patch failed for slug {slug}; continuing. Error: {exc} {detail_text}",
            file=sys.stderr,
        )

    for img_bytes, ext in built.images:
        try:
            client.upload_image(slug, img_bytes, extension=ext)
        except Exception as exc:
            detail = _exc_detail(exc)
            print(f"Warning: failed to upload image for {slug}: {exc} {detail}", file=sys.stderr)

    print(f"Migrated '{built.title}' -> slug {slug}")


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)
    recipes = load_recipes(args.input)

    client = None
    if not args.dry_run:
        client = MealieClient(base_url=args.base_url, token=args.token)
        if not args.token:
            try:
                username, password = prompt_credentials()
            except RuntimeError as exc:
                print(str(exc), file=sys.stderr)
                return 1
            if not username or not password:
                print("Username and password are required when token is not provided.", file=sys.stderr)
                return 1
            try:
                client.authenticate(username=username, password=password)
            except Exception as exc:
                detail = _exc_detail(exc)
                print(f"Authentication failed: {exc} {detail}", file=sys.stderr)
                return 1

    for recipe in recipes:
        try:
            process_recipe(recipe, client, args)
        except Exception as exc:
            if hasattr(exc, "response") and getattr(exc, "response") is not None:
                try:
                    detail = exc.response.text
                except Exception:
                    detail = ""
                print(f"Error migrating {recipe.source}: {exc}\nResponse: {detail}", file=sys.stderr)
            else:
                print(f"Error migrating {recipe.source}: {exc}", file=sys.stderr)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
