"""The theme kit is a copy from site-hub: it stays unchanged, and the pages load it first."""
import hashlib
import json
import re
from pathlib import Path

STATIC = Path(__file__).parent.parent / "dockerserver" / "static"


def test_theme_copy_is_unchanged():
    # Do not edit theme.css here. To update it, copy the file from site-hub again and put the new
    # commit and checksum into theme.json.
    meta = json.loads((STATIC / "theme.json").read_text())
    assert hashlib.sha256((STATIC / "theme.css").read_bytes()).hexdigest() == meta["sha256"]
    assert re.fullmatch(r"[0-9a-f]{40}", meta["commit"])


def test_pages_load_the_theme_before_their_own_rules(client):
    for page, own in (("/", "home.css"), ("/ui", "common.css"), ("/admin-ui", "common.css"), ("/welcome", "common.css")):
        html = client.get(page).text
        assert re.findall(r'<link rel="stylesheet" href="/static/([\w.]+)\?v=[0-9a-f]{12}">', html) == ["theme.css", own]
        assert '<meta name="color-scheme" content="light dark">' in html


def test_own_rules_use_only_theme_tokens():
    theme = (STATIC / "theme.css").read_text()
    tokens = set(re.findall(r"(--[\w-]+):", theme))
    for name in ("home.css", "common.css", "docs.css"):
        css = re.sub(r"/\*.*?\*/", "", (STATIC / name).read_text(), flags=re.S)
        assert not re.search(r"(?<![\w-])--[\w-]+\s*:", css), f"{name} redefines a token"
        assert not re.search(r"#[0-9a-fA-F]{3,8}\b|\brgba?\(|\bhsla?\(", css), f"{name} has its own color"
        assert set(re.findall(r"var\((--[\w-]+)", css)) <= tokens, name


def test_consent_page_and_messages_carry_the_theme(client):
    from dockerserver.oauth import _consent_html
    theme = (STATIC / "theme.css").read_text()
    assert "</" not in theme
    html = _consent_html("<b>App</b>", "example.com", False, "r", "c", "wrong")
    assert theme in html and "&lt;b&gt;App&lt;/b&gt;" in html and "<b>App</b>" not in html
    r = client.get("/oauth/consent?request=nope", headers={"host": "127.0.0.1:8800"})
    assert r.status_code == 400 and theme in r.text and "This authorization request has expired." in r.text


def test_api_pages_have_the_product_name_and_the_same_schema(client):
    for path, title in (("/docs", "fast-compute · API docs"), ("/redoc", "fast-compute · API reference")):
        html = client.get(path).text
        assert f"<title>{title}</title>" in html and '<a class="brand" href="/"' in html and "/openapi.json" in html
        for asset in re.findall(r'"(/static/[^"]+)"', html):
            assert "?v=" in asset and client.get(asset).status_code == 200, asset
        # nothing from outside but the viewer itself
        assert set(re.findall(r"https?://([^/\"]+)", html)) == {"cdn.jsdelivr.net"}
    assert client.get("/docs/oauth2-redirect").status_code == 200
    for path in ("/docs", "/docs/oauth2-redirect", "/redoc"):
        r = client.head(path)
        assert r.status_code == 200 and not r.content and r.headers["content-type"].startswith("text/html"), path
    schema = client.get("/openapi.json").json()
    assert schema["info"]["title"] == "DockerServer"
    assert not {"/docs", "/redoc", "/docs/oauth2-redirect"} & schema["paths"].keys()
