"""Snapshot of the site's design: templates, template parts, pages, menus and CSS.

The design lives in WordPress (Site Editor), not in Markdown. `wp-post site pull`
copies it into `.wordpress/site/` so the repository records what the live site
looks like, and `wp-post site status` reports drift. Both only ever read from
WordPress: there is no push.

Files hold the raw block markup exactly as WordPress stores it, plus a newline.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from wp_post.client import WordPressClient
from wp_post.errors import WPPostError
from wp_post.state import raw

SITE_DIR = Path(".wordpress") / "site"
MANIFEST = "manifest.json"


def _slug(template_id: str) -> str:
    # Template ids look like "theme-slug//single".
    return template_id.rsplit("//", 1)[-1]


def _text(value: str) -> str:
    return value.rstrip("\n") + "\n"


def fetch(client: WordPressClient) -> dict[str, str]:
    """Return {relative path: file text} for the live site design."""
    ro = client.read_only_view()
    files: dict[str, str] = {}
    manifest: list[dict[str, Any]] = []

    def add(kind: str, folder: str, name: str, item: dict[str, Any], ext: str = "html") -> None:
        path = f"{folder}/{name}.{ext}"
        files[path] = _text(raw(item, "content"))
        manifest.append(
            {
                "file": path,
                "kind": kind,
                "id": item.get("id"),
                "title": raw(item, "title"),
                # "theme" = untouched theme file, "custom" = edited in WordPress.
                "source": item.get("source"),
                **_seo(item),
            }
        )

    for item in ro.get("/wp/v2/templates", {"context": "edit"}) or []:
        add("template", "templates", _slug(item["id"]), item)
    for item in ro.get("/wp/v2/template-parts", {"context": "edit"}) or []:
        add("template-part", "parts", _slug(item["id"]), item)
    for item in ro.get_all("/wp/v2/pages", {"context": "edit", "status": "publish"}):
        add("page", "pages", item["slug"], item)
    for item in ro.get_all("/wp/v2/navigation", {"context": "edit", "status": "publish"}):
        add("navigation", "navigation", str(item["id"]), item)

    settings = ro.get("/wp/v2/settings") or {}
    site_settings = {"title": settings.get("title"), "tagline": settings.get("description")}
    files["settings.json"] = json.dumps(site_settings, indent=2, ensure_ascii=False) + "\n"
    manifest.append({"file": "settings.json", "kind": "settings"})

    css = _custom_css(ro)
    if css is not None:
        files["custom.css"] = _text(css)
        manifest.append({"file": "custom.css", "kind": "global-styles-css"})

    manifest.sort(key=lambda m: m["file"])
    files[MANIFEST] = json.dumps(manifest, indent=2, ensure_ascii=False) + "\n"
    return files


def _seo(item: dict[str, Any]) -> dict[str, str]:
    """A page's <title> and meta description, when Jetpack SEO sets them."""
    meta = item.get("meta")
    if not isinstance(meta, dict):
        return {}
    found = {
        "html_title": meta.get("jetpack_seo_html_title"),
        "description": meta.get("advanced_seo_description"),
    }
    return {k: v for k, v in found.items() if v}


def _custom_css(ro: WordPressClient) -> str | None:
    """The Additional CSS stored in the active theme's user global styles."""
    themes = ro.get("/wp/v2/themes", {"status": "active"}) or []
    if not themes:
        return None
    links = (themes[0].get("_links") or {}).get("wp:user-global-styles") or []
    if not links:
        return None
    href = links[0]["href"].split("?", 1)[0]
    if not href.startswith(ro.api_root):
        raise WPPostError(f"unexpected global styles address: {href}")
    styles = ro.get(href[len(ro.api_root) :], {"context": "edit"}) or {}
    return (styles.get("styles") or {}).get("css") or ""


def _local(repo_root: Path) -> dict[str, str]:
    base = repo_root / SITE_DIR
    if not base.is_dir():
        return {}
    return {
        p.relative_to(base).as_posix(): p.read_text(encoding="utf-8")
        for p in sorted(base.rglob("*"))
        if p.is_file()
    }


def diff(client: WordPressClient, repo_root: Path) -> dict[str, list[str]]:
    """Compare the live design with `.wordpress/site/`. Reads only."""
    remote, local = fetch(client), _local(repo_root)
    return {
        "changed": sorted(k for k in remote if k in local and remote[k] != local[k]),
        "new": sorted(k for k in remote if k not in local),
        "gone": sorted(k for k in local if k not in remote),
    }


def pull(client: WordPressClient, repo_root: Path) -> dict[str, list[str]]:
    """Write the live design into `.wordpress/site/`, removing files no longer live."""
    remote, local = fetch(client), _local(repo_root)
    base = repo_root / SITE_DIR
    result: dict[str, list[str]] = {"changed": [], "new": [], "gone": []}
    for rel, text in remote.items():
        if local.get(rel) == text:
            continue
        result["changed" if rel in local else "new"].append(rel)
        target = base / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    for rel in local:
        if rel not in remote:
            (base / rel).unlink()
            result["gone"].append(rel)
    return {k: sorted(v) for k, v in result.items()}
