"""The pages in a real browser, against the local demo instance (demo.py, invented data).

Needs `pip install playwright` and either Google Chrome or `playwright install chromium`;
skipped without them.
"""
import json
import os
import re

import httpx
import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect      # (page.wait_for_function needs eval, which the CSP forbids)

from demo import Demo  # noqa: E402
from test_oauth import CALLBACK, pkce, register  # noqa: E402

WIDTHS = (1440, 1024, 768, 390, 320)
TABS = {
    "users": ["#create-form button", "#users table"], "jobs": ["#job-status", "#jobs-refresh", "#jobs table"],
    "nodes": ["#nodes-refresh", "#nodes-auto", "#nodes .node-card", "#nodes-jobs table"],
    "usage": ["#usage-form button", "#usage table"], "sites": ["#sites-refresh", "#sites-summary table", "#sites table"],
    "lambda": ["#lam-new", "#lam-refresh", "#lam-nodes table", "#lam-cred-form button", "#lam-test-btn"],
    "caddy": ["#caddy-editor", "#caddy-validate", "#caddy-apply", "#caddy-revert", "#caddy-sites table"]}


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    os.environ["NO_PROXY"] = "*"        # a system proxy must not see requests to 127.0.0.1
    d = Demo(tmp_path_factory.mktemp("demo"))
    yield d
    d.stop()


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as p:
        b = None
        for kw in ({"channel": "chrome"}, {}):
            try:
                b = p.chromium.launch(**kw)
                break
            except sync_api.Error:
                pass
        if b is None:
            pytest.skip("no Chrome or Chromium")
        yield b
        b.close()


@pytest.fixture
def open_page(demo, browser):
    """open_page(path, user=, lang=, ...): the page, with every console message, script error and
    outside request collected; the test fails if there was one."""
    contexts, problems = [], []

    def go(path, user=None, lang=None, width=1440, dark=False, motion="reduce", tab=None, outside=()):
        cx = browser.new_context(viewport={"width": width, "height": 800}, locale="en-US", reduced_motion=motion,
                                 color_scheme="dark" if dark else "light")
        cx.set_default_timeout(10000)
        contexts.append(cx)
        store = {"fastcompute_lang": lang, "fastcompute_ui_tab": tab}
        cx.add_init_script("".join(f"localStorage.getItem({json.dumps(k)}) || localStorage.setItem({json.dumps(k)}, {json.dumps(v)});"
                                   for k, v in store.items() if v))
        if user:
            cx.add_init_script(f"sessionStorage.setItem('dockerserver_token', {json.dumps(demo.tokens[user])})")
        pg = cx.new_page()
        pg.on("pageerror", lambda e: problems.append(str(e)))
        # the browser itself reports a 4xx answer (expired page, missing favicon): not a page error
        pg.on("console", lambda m: problems.append(m.text) if m.type in ("error", "warning")
              and not m.text.startswith("Failed to load resource: the server responded") else None)
        pg.on("request", lambda r: None if r.url.startswith((demo.base, "data:", "blob:", *outside)) else problems.append(r.url))
        pg.goto(path if path.startswith("http") else demo.base + path)
        pg.wait_for_load_state("networkidle")
        return pg
    yield go
    for cx in contexts:
        cx.close()
    assert not problems


def consent_url(demo):
    cid = register(demo.base).json()["client_id"]
    r = httpx.get(f"{demo.base}/authorize", params={
        "response_type": "code", "client_id": cid, "redirect_uri": CALLBACK, "code_challenge": pkce()[1],
        "code_challenge_method": "S256", "state": "x", "scope": "mcp", "resource": f"{demo.base}/mcp"})
    return r.headers["location"]


def no_sideways_scroll(pg, what):
    for w in WIDTHS:
        pg.set_viewport_size({"width": w, "height": 800})
        assert pg.evaluate("document.documentElement.scrollWidth") <= w, (what, w)


@pytest.mark.parametrize("lang", ["zh", "en"])
def test_home(open_page, lang):
    pg = open_page("/", lang=lang)
    assert pg.evaluate("document.documentElement.lang") == {"zh": "zh-CN", "en": "en"}[lang]
    for s in (".hero", ".stats", "#features", "#arch", "#sites", "#how", "#pricing", "#faq", "#access", ".foot"):
        assert pg.locator(s).is_visible() and pg.locator(s).inner_text().strip(), s
    assert pg.locator("h1 em").inner_text() in ("代码在集群上运行。", "Run it on a cluster.")
    assert pg.evaluate("[...document.querySelectorAll('[data-i18n], [data-i18n-html]')].every(n => n.textContent.trim())")
    assert pg.locator("#feature-grid .card").count() == 6 and pg.locator("#how-grid .card").count() == 3
    # calculator: 4 CPUs for one hour
    pg.locator("#c-cpu").fill("4")
    pg.locator("#c-min").fill("60")
    assert pg.locator("#o-cost").inner_text().startswith("4.00")
    pg.locator("#faq-list summary").first.click()
    assert pg.locator("#faq-list details p").first.is_visible()
    no_sideways_scroll(pg, f"home {lang}")
    # the other language, and back
    pg.click("#lang-btn")
    assert pg.evaluate("document.documentElement.lang") == {"zh": "en", "en": "zh-CN"}[lang]


def test_home_access_form(open_page):
    pg = open_page("/", lang="en")
    pg.click("#lead-form button")
    assert "contact" in pg.locator("#lead-msg.error").inner_text()
    pg.fill("#lead-form [name=contact]", "someone@example.com")
    pg.click("#lead-form button")
    pg.wait_for_selector("#lead-msg.ok")
    assert pg.input_value("#lead-form [name=contact]") == ""


@pytest.mark.parametrize("width", [1440, 320])
def test_home_advisor_chat(open_page, width):
    pg = open_page("/", lang="en", width=width)
    pg.click(".hero [data-open-chat]")
    expect(pg.locator("#chat-text")).to_be_focused()
    assert not pg.locator("#chat-fab").is_visible()
    pg.locator("#chat-chips button").first.click()
    expect(pg.locator("#chat-log .msg.bot:not(.typing)")).to_have_count(2)
    pg.fill("#chat-text", "Can I host a website?")
    pg.keyboard.press("Enter")
    expect(pg.locator("#chat-log .msg.bot:not(.typing)")).to_have_count(3)
    pg.click("#chat-reset")
    assert pg.locator("#chat-log .msg").count() == 1
    pg.keyboard.press("Escape")
    assert not pg.locator("#chat").is_visible() and pg.locator("#chat-fab").is_visible()


def test_home_motion(open_page):
    running = "document.getAnimations().filter(a => a.playState === 'running').length"
    pg = open_page("/", lang="en")
    assert pg.evaluate(running) == 0 and "94.8%" in pg.locator("#term").inner_text()
    pg = open_page("/", lang="en", motion="no-preference")
    pg.wait_for_selector("#term .caret")
    assert pg.evaluate(running) > 0


@pytest.mark.parametrize("path", ["/", "/ui", "/admin-ui", "/welcome", "consent"])
def test_focus_outline_is_visible(open_page, demo, path):
    pg = open_page(consent_url(demo) if path == "consent" else path, lang="en")
    seen = 0
    for _ in range(8):
        pg.keyboard.press("Tab")
        width = pg.evaluate("document.activeElement === document.body ? -1 : "
                            "getComputedStyle(document.activeElement).outlineStyle === 'solid' ? "
                            "parseFloat(getComputedStyle(document.activeElement).outlineWidth) : 0")
        assert width == -1 or width >= 2, pg.evaluate("document.activeElement.outerHTML")
        seen += width >= 2
    assert seen >= 3


def test_sign_in_and_out(open_page, demo):
    for path, user in (("/ui", "alice"), ("/admin-ui", "root")):
        pg = open_page(path)
        pg.fill("#token-input", "ds_wrong")
        pg.click("#login-form button")
        expect(pg.locator("#login-err")).to_contain_text("Invalid")
        no_sideways_scroll(pg, f"{path} sign-in")
        pg.fill("#token-input", demo.tokens[user])
        pg.click("#login-form button")
        pg.wait_for_selector("#app:not(.hidden)")
        assert user in pg.locator("#who").text_content()
        pg.set_viewport_size({"width": 1440, "height": 800})
        pg.click("#logout")
        pg.wait_for_selector("#login:not(.hidden)")


def test_admin_tabs(open_page):
    pg = open_page("/admin-ui", user="root")
    for tab, parts in TABS.items():
        pg.set_viewport_size({"width": 1440, "height": 800})
        pg.click(f'nav button[data-tab="{tab}"]')
        for part in parts:
            pg.locator(part).first.wait_for(state="visible")
        assert pg.locator("section[data-tab]:visible").count() == 1
        assert pg.locator("nav [aria-current=page]").get_attribute("data-tab") == tab
        assert not re.search(r"null|undefined|NaN|\[object", pg.locator("main").inner_text()), tab
        no_sideways_scroll(pg, f"admin {tab}")


def test_admin_actions(open_page):
    pg = open_page("/admin-ui", user="root")
    pg.on("dialog", lambda d: d.accept())
    pg.fill("#create-form [name=name]", "dave")
    pg.click("#create-form button")
    assert pg.locator("#new-token .token").inner_text().startswith("ds_")
    pg.locator("#users tr", has_text="dave").get_by_role("button").click()
    pg.locator("#user-detail h3", has_text="Ledger").wait_for()
    pg.locator("#user-detail").get_by_role("button", name="Save limits").click()
    pg.locator("#user-detail .notice.good").wait_for()
    # jobs: filter by status
    pg.click('nav button[data-tab="jobs"]')
    pg.select_option("#job-status", "failed")
    expect(pg.locator("#jobs .pill")).to_have_text(["failed"])
    # nodes: drain and resume
    pg.click('nav button[data-tab="nodes"]')
    card = pg.locator(".node-card", has_text="mini")
    card.get_by_role("button", name="Drain").click()
    card.locator(".pill.warn", has_text="draining").wait_for()
    card.get_by_role("button", name="Resume").click()
    card.locator(".pill.good", has_text="online").wait_for()
    # Lambda: edit a node, save it, run the checks with a test job
    pg.click('nav button[data-tab="lambda"]')
    pg.locator("#lam-nodes").get_by_role("button", name="Edit").click()
    assert pg.input_value("#lam-form [name=function]") == "fast-compute-job"
    pg.fill("#lam-form [name=max_concurrency]", "5")
    pg.click("#lam-form button[type=submit]")
    pg.locator("#lam-nodes .notice.good").wait_for()
    pg.check("#lam-test-form [name=run_job]")
    pg.click("#lam-test-btn")
    pg.locator("#lam-test-result .pill.good").wait_for()
    assert "hello from lambda" in pg.locator("#lam-test-result .checks li").last.inner_text()
    pg.click("#lam-new")
    assert pg.input_value("#lam-form [name=function]") == "" and pg.input_value("#lam-form [name=prefix]")
    # Caddy: a broken file is refused, the good one is valid
    pg.click('nav button[data-tab="caddy"]')
    pg.locator("#caddy-sites table").wait_for()
    good = pg.input_value("#caddy-editor")
    pg.fill("#caddy-editor", "a {\n\tBROKEN\n}\n")
    assert pg.locator("#caddy-dirty").inner_text() == "unsaved edits"
    pg.click("#caddy-validate")
    pg.locator("#caddy-result .error").wait_for()
    pg.fill("#caddy-editor", good)
    pg.click("#caddy-validate")
    pg.locator("#caddy-result .s-succeeded").wait_for()


def test_a_refused_secret_is_not_shown(open_page):
    """The server's 422 detail repeats the refused value; the page shows field and message only."""
    pg = open_page("/admin-ui", user="root", tab="lambda")
    pg.click('nav button[data-tab="lambda"]')
    key, secret = "#lam-cred-form [name=access_key_id]", "#lam-cred-form [name=secret_access_key]"
    pg.locator("#lam-cred .kv").wait_for()
    # the browser stops a value that is too short or too long
    assert [pg.get_attribute(s, a) for s in (key, secret) for a in ("minlength", "maxlength")] == ["16", "128", "16", "256"]
    pg.fill(key, "AKIAEXAMPLEEXAMPLE00")
    pg.fill(secret, "tooshort")
    assert not pg.evaluate("document.querySelector('#lam-cred-form').checkValidity()")

    def refused(form, box, field, value, message):
        with pg.expect_response(lambda r: r.status == 422) as got:
            pg.click(f"{form} button[type=submit]")
        assert value in got.value.text()        # the server still answers as before
        note = pg.locator(f"{box} .notice.bad").first
        expect(note).to_contain_text(message)
        assert field in note.inner_text() and value not in pg.locator("body").inner_text()
    # long enough only because of the spaces, which the page cuts off
    pg.fill(secret, "tooshort            ")
    refused("#lam-cred-form", "#lam-cred", "secret_access_key", "tooshort", "at least 16 characters")
    pg.reload()
    pg.locator("#lam-cred .kv").wait_for()
    pg.fill(key, "AKIASHORT            ")
    pg.fill(secret, "example-only-not-a-real-secret")
    refused("#lam-cred-form", "#lam-cred", "access_key_id", "AKIASHORT", "at least 16 characters")
    # the same for a variable's value, without the limit in the page
    pg = open_page("/ui", user="alice", tab="dashboard")
    pg.locator("#env table").wait_for()
    pg.evaluate("document.querySelector('#env-form [name=value]').removeAttribute('maxlength')")
    pg.fill("#env-form [name=name]", "LONG")
    pg.fill("#env-form [name=value]", "hush" * 1025)
    refused("#env-form", "#env", "value", "hush", "at most 4096 characters")


def test_editing_a_lambda_node_keeps_its_endpoints(open_page, demo):
    urls = {"s3_endpoint_url": "http://127.0.0.1:9000", "lambda_endpoint_url": "https://lambda.example:8443"}
    auth = {"Authorization": f"Bearer {demo.tokens['root']}"}
    url = f"{demo.base}/admin/lambda/nodes/own-endpoint"
    node = {"function": "fast-compute-job", "bucket": "fc-jobs-example", "region": "eu-west-2"}
    httpx.put(url, headers=auth, json={**node, **urls}).raise_for_status()

    def saved():
        nodes = httpx.get(f"{demo.base}/admin/lambda", headers=auth).json()["nodes"]
        return next(n for n in nodes if n["name"] == "own-endpoint")

    def edit():
        pg.locator("#lam-nodes tr", has_text="own-endpoint").get_by_role("button", name="Edit").click()

    def save():
        pg.click("#lam-form button[type=submit]")
        pg.locator("#lam-edit").wait_for(state="hidden")
    try:
        before = saved()
        pg = open_page("/admin-ui", user="root", tab="lambda")
        pg.click('nav button[data-tab="lambda"]')
        edit()
        pg.fill("#lam-form [name=max_concurrency]", "5")
        no_sideways_scroll(pg, "lambda form")
        save()
        after = saved()
        settings = lambda n: {k: v for k, v in n.items() if k not in ("online", "error", "draining")}   # noqa: E731
        assert settings(after) == {**settings(before), "max_concurrency": 5}
        # shown, so they can be removed too; a new node starts without them
        edit()
        for k, v in urls.items():
            assert pg.input_value(f"#lam-form [name={k}]") == v
        pg.click("#lam-new")
        assert [pg.input_value(f"#lam-form [name={k}]") for k in urls] == ["", ""]
        edit()
        pg.fill("#lam-form [name=s3_endpoint_url]", "")
        save()
        assert "s3_endpoint_url" not in saved() and saved()["lambda_endpoint_url"] == urls["lambda_endpoint_url"]
    finally:
        httpx.delete(url, headers=auth).raise_for_status()


def test_user_console(open_page):
    pg = open_page("/ui", user="alice", lang="en", tab="dashboard")
    pg.on("dialog", lambda d: d.accept())
    for part in ("#stats .stat", "#jobs table", "#env table", "#sites table", "#per-day table"):
        pg.locator(part).first.wait_for(state="visible")
    pg.locator("#jobs tbody tr", has_text="succeeded").first.click()
    expect(pg.locator("#job-detail .logs")).to_contain_text("accuracy")
    no_sideways_scroll(pg, "ui dashboard")
    pg.set_viewport_size({"width": 1440, "height": 800})
    pg.get_by_role("button", name="Show values").click()
    pg.locator("#env", has_text="not-a-real-key").wait_for()
    pg.fill("#env-form [name=name]", "EXTRA")
    pg.fill("#env-form [name=value]", "1")
    pg.click("#env-form button")
    row = pg.locator("#env tr", has_text="EXTRA")
    row.get_by_role("button", name="Delete").click()
    row.wait_for(state="detached")
    pg.click('nav button[data-tab="welcome"]')
    assert pg.locator("#welcome .panel").count() == 8 and "Your account" in pg.locator("#welcome").inner_text()
    no_sideways_scroll(pg, "ui welcome")


def test_user_console_without_data(open_page):
    pg = open_page("/ui", user="bob", tab="dashboard")
    pg.locator("#env", has_text="No variables yet.").wait_for()
    assert "null" not in pg.locator("main").inner_text()


def test_welcome(open_page):
    pg = open_page("/welcome", lang="en")
    assert pg.locator("#welcome .panel").count() == 8 and pg.locator(".codebox .copy").count() == 6
    no_sideways_scroll(pg, "welcome en")
    pg.get_by_role("button", name="中文").click()
    assert "欢迎使用" in pg.locator("#welcome").inner_text()
    no_sideways_scroll(pg, "welcome zh")


def test_consent_page(open_page, demo):
    pg = open_page(consent_url(demo))
    no_sideways_scroll(pg, "consent")
    assert pg.evaluate("getComputedStyle(document.querySelector('.btn')).borderRadius") == "10px"   # the kit applies
    pg.fill("#t", "ds_wrong")
    pg.get_by_role("button", name="Approve").click()
    assert "not valid" in pg.locator(".notice.bad").inner_text()
    pg = open_page("/oauth/consent?request=nope")
    assert "expired" in pg.locator("main").inner_text()
    no_sideways_scroll(pg, "consent expired")


CDN = ("https://cdn.jsdelivr.net/", "https://cdn.redoc.ly/")


@pytest.fixture(scope="module")
def cdn():
    try:
        httpx.head(CDN[0] + "npm/redoc@2/package.json", timeout=5, follow_redirects=True).raise_for_status()
    except httpx.HTTPError:
        pytest.skip("the API viewers load from cdn.jsdelivr.net, which is not reachable")


@pytest.mark.parametrize("dark", [False, True])
def test_api_docs(open_page, cdn, dark):
    pg = open_page("/docs", dark=dark, outside=CDN)
    assert pg.evaluate("document.documentElement.classList.contains('dark-mode')") is dark
    expect(pg).to_have_title("fast-compute · API docs")
    expect(pg.locator(".swagger-ui .info .title")).to_contain_text("fast-compute")
    op = pg.locator("#operations-default-health_health_get")
    op.locator(".opblock-summary-control").click()
    op.get_by_role("button", name="Try it out").click()
    op.get_by_role("button", name="Execute").click()
    expect(op.locator(".live-responses-table .response-col_status").last).to_contain_text("200")
    schema = pg.locator(".models article", has_text="AdminJobOut").first
    schema.locator("button").first.click()
    expect(schema).to_contain_text("cost_hours")
    no_sideways_scroll(pg, "docs")
    pg.click(".top .brand")
    assert pg.url == pg.evaluate("location.origin") + "/"


@pytest.mark.parametrize("dark", [False, True])
def test_api_reference(open_page, cdn, dark):
    pg = open_page("/redoc", dark=dark, outside=CDN)
    expect(pg).to_have_title("fast-compute · API reference")
    expect(pg.locator("#redoc h1").first).to_contain_text("fast-compute")
    pg.locator("#redoc [role=menuitem]", has_text="Submit Job").first.click()
    expect(pg.locator("#redoc")).to_contain_text("command")
    no_sideways_scroll(pg, "redoc")


CONTRAST = """() => {   // text on its nearest solid background, WCAG AA
  const c = document.createElement('canvas').getContext('2d', { willReadFrequently: true });
  const rgb = s => { c.clearRect(0, 0, 1, 1); c.fillStyle = s; c.fillRect(0, 0, 1, 1); return [...c.getImageData(0, 0, 1, 1).data]; };
  const lum = p => { const [r, g, b] = p.map(v => (v /= 255) <= .03928 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4); return .2126 * r + .7152 * g + .0722 * b; };
  const bad = [];
  for (const n of document.querySelectorAll('body *')) {
    if (n.closest('svg') || !n.checkVisibility() || n.disabled || !n.getClientRects().length) continue;
    if (![...n.childNodes].some(t => t.nodeType === 3 && t.data.trim())) continue;
    let b = n; while (b && rgb(getComputedStyle(b).backgroundColor)[3] < 255) b = b.parentElement;
    const st = getComputedStyle(n), size = parseFloat(st.fontSize);
    const [x, y] = [lum(rgb(st.color)), lum(rgb(b ? getComputedStyle(b).backgroundColor : '#fff'))];
    const ratio = (Math.max(x, y) + .05) / (Math.min(x, y) + .05);
    const need = size >= 24 || (size >= 18.6 && st.fontWeight >= 700) ? 3 : 4.5;
    if (ratio < need) bad.push([n.className, n.textContent.trim().slice(0, 30), ratio.toFixed(2)]);
  }
  return bad; }"""


@pytest.mark.parametrize("dark", [False, True])
def test_text_contrast(open_page, demo, dark):
    for path, user in (("/", None), ("/welcome", None), ("/ui", "alice"), (consent_url(demo), None)):
        pg = open_page(path, user=user, dark=dark, tab="dashboard")
        assert pg.evaluate(CONTRAST) == [], path
    pg = open_page("/admin-ui", user="root", dark=dark)
    for tab, parts in TABS.items():
        pg.click(f'nav button[data-tab="{tab}"]')
        pg.locator(parts[-1]).first.wait_for(state="visible")
        pg.mouse.move(0, 0)
        assert pg.evaluate(CONTRAST) == [], tab
