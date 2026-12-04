"""`wp-post site pull|status`: the design snapshot in .wordpress/site/."""

from __future__ import annotations

import json

from wp_post import site

API = "https://blog.example/wp-json"


class StubClient:
    """Just the read calls site.py makes. Any write would be an AttributeError."""

    api_root = API

    def __init__(self, css: str = ".a{color:red}"):
        self.css = css
        self.single = "<!-- wp:post-title /-->"

    def read_only_view(self):
        return self

    def get(self, path, params=None):
        if path == "/wp/v2/templates":
            return [
                {
                    "id": "theme//single",
                    "source": "custom",
                    "title": {"raw": "Single"},
                    "content": {"raw": self.single},
                }
            ]
        if path == "/wp/v2/template-parts":
            return [
                {
                    "id": "theme//footer",
                    "source": "theme",
                    "title": {"raw": "Footer"},
                    "content": {"raw": "<!-- wp:paragraph --><p>©</p><!-- /wp:paragraph -->\n"},
                }
            ]
        if path == "/wp/v2/themes":
            return [
                {"_links": {"wp:user-global-styles": [{"href": f"{API}/wp/v2/global-styles/7"}]}}
            ]
        if path == "/wp/v2/settings":
            return {"title": "Blog", "description": "A tagline", "admin_email": "x@example.com"}
        if path == "/wp/v2/global-styles/7":
            return {"styles": {"css": self.css}}
        raise AssertionError(path)

    def get_all(self, path, params=None):
        if path == "/wp/v2/pages":
            return [
                {
                    "id": 30,
                    "slug": "about",
                    "title": {"raw": "About"},
                    "content": {"raw": "Hi"},
                    "meta": {"jetpack_seo_html_title": "About | Blog", "other": 1},
                }
            ]
        if path == "/wp/v2/navigation":
            return [{"id": 28, "title": {"raw": "Header"}, "content": {"raw": "<!-- nav -->"}}]
        raise AssertionError(path)


def test_pull_writes_one_file_per_item(tmp_path):
    result = site.pull(StubClient(), tmp_path)

    base = tmp_path / site.SITE_DIR
    assert (base / "templates/single.html").read_text() == "<!-- wp:post-title /-->\n"
    assert (base / "parts/footer.html").read_text().endswith("<!-- /wp:paragraph -->\n")
    assert (base / "pages/about.html").read_text() == "Hi\n"
    assert (base / "navigation/28.html").exists()
    assert (base / "custom.css").read_text() == ".a{color:red}\n"
    manifest = json.loads((base / "manifest.json").read_text())
    assert {m["file"]: m.get("source") for m in manifest}["templates/single.html"] == "custom"
    about = next(m for m in manifest if m["file"] == "pages/about.html")
    assert about["html_title"] == "About | Blog" and "description" not in about
    assert json.loads((base / "settings.json").read_text()) == {
        "title": "Blog",
        "tagline": "A tagline",
    }
    assert len(result["new"]) == 7 and not result["changed"] and not result["gone"]


def test_status_reports_drift_and_pull_clears_it(tmp_path):
    client = StubClient()
    site.pull(client, tmp_path)
    assert not any(site.diff(client, tmp_path).values())

    client.single = '<!-- wp:post-title {"isLink":false} /-->'
    client.css = ".a{color:blue}"
    stale = tmp_path / site.SITE_DIR / "templates" / "old.html"
    stale.write_text("gone\n")

    drift = site.diff(client, tmp_path)
    assert drift == {
        "changed": ["custom.css", "templates/single.html"],
        "new": [],
        "gone": ["templates/old.html"],
    }
    assert stale.exists(), "status must not touch files"

    assert site.pull(client, tmp_path) == drift
    assert not stale.exists()
    assert not any(site.diff(client, tmp_path).values())
