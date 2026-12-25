"""/docs (Swagger UI) and /redoc with the product name, a link home and the site's look.

The two viewers are the ones FastAPI uses, from the same CDN, and they read the unchanged
/openapi.json. theme.css is loaded in a CSS layer and static/docs.css resets it inside the viewers,
so the kit styles only what is ours there: the page, the top bar and the type.
"""
from fastapi.openapi.docs import get_swagger_ui_html

REDOC_JS = "https://cdn.jsdelivr.net/npm/redoc@2/bundles/redoc.standalone.js"

_HEAD = """<meta charset="utf-8">
<meta name="color-scheme" content="light dark">
<style>@import url("/static/theme.css") layer(kit);</style>
<link rel="stylesheet" href="/static/docs.css">
"""
_TOP = """<header class="top"><div class="in wide"><a class="brand" href="/" title="fast-compute home">\
<svg viewBox="0 0 32 32" aria-hidden="true"><rect width="32" height="32" rx="9"/>\
<path d="M17.5 6 9 18h6l-1.5 8L22 14h-6z"/></svg>fast-compute</a>\
<a class="btn line small" href="/">Home</a></div></header>
"""
# Swagger UI has a dark mode of its own: a class on <html>
_SWAGGER_DARK = """<script>
const dark = matchMedia("(prefers-color-scheme: dark)");
const setDark = () => document.documentElement.classList.toggle("dark-mode", dark.matches);
setDark(); dark.addEventListener("change", setDark);
</script>
"""


def swagger_page(openapi_url: str, oauth2_redirect_url: str) -> str:
    html = get_swagger_ui_html(openapi_url=openapi_url, title="fast-compute · API docs",
                               oauth2_redirect_url=oauth2_redirect_url,
                               swagger_favicon_url="data:,").body.decode()
    return html.replace("<head>", "<head>\n" + _HEAD + _SWAGGER_DARK, 1).replace("<body>", "<body>\n" + _TOP, 1)


def redoc_page(openapi_url: str) -> str:
    return f"""<!DOCTYPE html>
<html>
<head>
{_HEAD}<meta name="viewport" content="width=device-width, initial-scale=1">
<title>fast-compute · API reference</title>
<link rel="shortcut icon" href="data:,">
</head>
<body>
{_TOP}<noscript>ReDoc requires Javascript to function. Please enable it to browse the documentation.</noscript>
<div id="redoc"></div>
<script src="{REDOC_JS}"></script>
<script src="/static/redoc-theme.js"></script>
<script>Redoc.init("{openapi_url}", redocOptions(), document.getElementById("redoc"));</script>
</body>
</html>"""
