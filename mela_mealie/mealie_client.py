import json
from dataclasses import dataclass
from io import BytesIO
from typing import Any, Dict, Optional, Tuple

import requests
from PIL import Image, UnidentifiedImageError


@dataclass
class MealieClient:
    base_url: str
    token: Optional[str] = None
    timeout: float = 15.0
    max_image_bytes: int = 900_000
    max_image_side: int = 1600

    def __post_init__(self) -> None:
        self.session = requests.Session()
        if self.token:
            self.session.headers.update({"Authorization": f"Bearer {self.token}"})

    def authenticate(self, username: str, password: str, remember_me: bool = False) -> None:
        url = f"{self.base_url}/api/auth/token"
        resp = self.session.post(
            url,
            data={"username": username, "password": password, "remember_me": remember_me},
            timeout=self.timeout,
        )
        resp.raise_for_status()
        data = resp.json()
        access_token = data.get("access_token") or data.get("token") or data.get("accessToken")
        if not access_token:
            raise RuntimeError("Token response did not contain an access token")
        self.token = access_token
        self.session.headers.update({"Authorization": f"Bearer {self.token}"})

    def create_from_schema(self, recipe: dict, source_url: Optional[str], include_tags: bool = False) -> Any:
        url = f"{self.base_url}/api/recipes/create/html-or-json"
        payload = {"data": json.dumps(recipe), "includeTags": include_tags}
        if source_url:
            payload["url"] = source_url
        resp = self.session.post(url, json=payload, timeout=self.timeout)
        resp.raise_for_status()
        if resp.headers.get("content-type", "").startswith("application/json"):
            return resp.json()
        return None

    def search_recipe(self, name: str) -> Optional[str]:
        url = f"{self.base_url}/api/recipes"
        resp = self.session.get(url, params={"search": name, "perPage": 5}, timeout=self.timeout)
        resp.raise_for_status()
        data = resp.json()
        items = data.get("items") or []
        # Prefer exact name matches, and skip corrupted results that 500 on fetch.
        candidates = [item for item in items if item.get("name") == name] + items
        seen = set()
        for item in candidates:
            slug = item.get("slug") or item.get("id")
            if not slug or slug in seen:
                continue
            seen.add(slug)
            try:
                self.get_recipe(slug)
                return slug
            except Exception:
                continue
        return None

    def patch_recipe(self, slug: str, payload: Dict[str, Any]) -> None:
        url = f"{self.base_url}/api/recipes/{slug}"
        resp = self.session.patch(url, json=payload, timeout=self.timeout)
        resp.raise_for_status()

    def put_recipe(self, slug: str, payload: Dict[str, Any]) -> None:
        url = f"{self.base_url}/api/recipes/{slug}"
        resp = self.session.put(url, json=payload, timeout=self.timeout)
        resp.raise_for_status()

    def _prepare_image_for_upload(self, image_bytes: bytes, extension: str) -> Tuple[bytes, str]:
        """Downsize and recompress large images to avoid nginx 413 errors."""
        if len(image_bytes) <= self.max_image_bytes:
            return image_bytes, extension

        try:
            with Image.open(BytesIO(image_bytes)) as img:
                img = img.convert("RGB")
                width, height = img.size
                scale = min(self.max_image_side / width, self.max_image_side / height, 1.0)
                if scale < 1.0:
                    new_size = (max(1, int(width * scale)), max(1, int(height * scale)))
                    img = img.resize(new_size, Image.LANCZOS)

                compressed: bytes = image_bytes
                for quality in (85, 75, 65, 55, 45):
                    buf = BytesIO()
                    img.save(buf, format="JPEG", optimize=True, quality=quality)
                    candidate = buf.getvalue()
                    compressed = candidate
                    if len(candidate) <= self.max_image_bytes:
                        return candidate, "jpg"
                return compressed, "jpg"
        except UnidentifiedImageError:
            return image_bytes, extension
        except Exception:
            return image_bytes, extension

    def upload_image(self, slug: str, image_bytes: bytes, extension: str = "png") -> None:
        url = f"{self.base_url}/api/recipes/{slug}/image"
        processed_bytes, processed_ext = self._prepare_image_for_upload(image_bytes, extension)
        files = {"image": ("image." + processed_ext, processed_bytes)}
        data = {"extension": processed_ext}
        resp = self.session.put(url, files=files, data=data, timeout=self.timeout)
        resp.raise_for_status()

    def get_recipe(self, slug: str) -> Dict[str, Any]:
        url = f"{self.base_url}/api/recipes/{slug}"
        resp = self.session.get(url, timeout=self.timeout)
        resp.raise_for_status()
        return resp.json()

    def list_categories(self) -> Dict[str, Dict[str, Any]]:
        """Return existing categories keyed by name."""
        url = f"{self.base_url}/api/organizers/categories"
        resp = self.session.get(url, params={"perPage": 200}, timeout=self.timeout)
        resp.raise_for_status()
        data = resp.json()
        items = data.get("items") or data
        return {item["name"]: item for item in items if isinstance(item, dict) and "name" in item}

    def create_category(self, name: str) -> Dict[str, Any]:
        url = f"{self.base_url}/api/organizers/categories"
        resp = self.session.post(url, json={"name": name}, timeout=self.timeout)
        resp.raise_for_status()
        return resp.json()

    def assign_categories(self, recipes: list[str], categories: list[Dict[str, Any]]) -> None:
        url = f"{self.base_url}/api/recipes/bulk-actions/categorize"
        payload = {"recipes": recipes, "categories": categories}
        resp = self.session.post(url, json=payload, timeout=self.timeout)
        resp.raise_for_status()

    def delete_recipe(self, slug: str) -> None:
        url = f"{self.base_url}/api/recipes/{slug}"
        resp = self.session.delete(url, timeout=self.timeout)
        resp.raise_for_status()
