"""Browser checks against the built UI with a temporary database."""
import json, os, subprocess, sys, tempfile, time, urllib.request
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT, URL, failed = Path(__file__).resolve().parents[1], "http://localhost:8766", []
db = Path(tempfile.mkdtemp()) / "ui.db"
def start(registration):
    env = {**os.environ, "APP_PASSWORD": "code", "REGISTRATION": registration, "COOKIE_SECURE": "false",
           "DATABASE_PATH": str(db), "OLLAMA_URL": "http://127.0.0.1:1", "RATE_LIMIT_ATTEMPTS": "50", "WEB_ACCESS": "true"}
    p = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--app-dir", str(ROOT / "backend"), "--port", "8766", "--log-level", "error"], env=env)
    for _ in range(100):
        try: urllib.request.urlopen(URL + "/api/health/live"); return p
        except OSError: time.sleep(0.1)
    raise SystemExit("no server")
def check(name, ok):
    print("PASS" if ok else "FAIL", name); ok or failed.append(name)

server = start("closed")
try:
    with sync_playwright() as pw:
        page = pw.chromium.launch().new_page(viewport={"width": 1280, "height": 800}); page.set_default_timeout(8000)
        field = lambda n: page.locator(f"input[name={n}]")
        def fill(**kw):
            for k, v in kw.items(): field(k).fill(v)
        page.goto(URL)
        fill(username="admin", email="a@x.io", display_name="Admin", password="long-password-1", confirm="different-pass", setup_code="code")
        page.get_by_role("button", name="Create account").click()
        check("password mismatch shown", page.get_by_text("don’t match").is_visible())
        page.get_by_role("button", name="Show password").click()
        check("password visibility toggle", field("password").get_attribute("type") == "text")
        field("confirm").fill("long-password-1"); page.get_by_role("button", name="Create account").click()
        page.get_by_role("button", name="Keep JARVIS").click()
        opener = page.get_by_role("button", name="Settings", exact=True); opener.click()
        dialog = page.locator("dialog[open]")
        check("settings opens as a modal", dialog.is_visible() and page.evaluate("document.querySelector('dialog:modal') !== null"))
        for _ in range(12): page.keyboard.press("Tab")
        check("focus stays off the background", page.evaluate("document.activeElement === document.body || !!document.activeElement.closest('dialog')"))
        for name in ["General", "Profile", "Appearance", "Memory", "Web", "Security", "Sessions", "Administration"]:
            dialog.get_by_role("button", name=name, exact=True).click()
            check(f"section {name}", dialog.locator(f"section[aria-label={name}]").is_visible())
        dialog.get_by_role("button", name="Memory", exact=True).click()
        box = dialog.get_by_label("Extract memories automatically"); box.click(); page.wait_for_timeout(500)
        page.keyboard.press("Escape")
        check("Escape closes and restores focus", dialog.count() == 0 and opener.evaluate("e => e === document.activeElement"))
        page.reload(); opener.click(); dialog.get_by_role("button", name="Memory", exact=True).click()
        check("memory setting persists", not box.is_checked())
        dialog.get_by_label("Memory text").fill("draft"); page.mouse.click(5, 5)
        check("backdrop keeps unsaved text", dialog.count() == 1)
        dialog.get_by_label("Memory text").fill(""); page.mouse.click(5, 5)
        check("backdrop closes", dialog.count() == 0)
        page.set_viewport_size({"width": 375, "height": 700}); page.reload()
        page.get_by_role("button", name="Toggle sidebar").click(); opener.click()
        fits = "document.documentElement.scrollWidth <= innerWidth && document.querySelector('dialog').getBoundingClientRect().right <= innerWidth"
        check("mobile dialog fits", page.evaluate(fits))
        dialog.get_by_role("button", name="Sign out").click()
        page.get_by_role("button", name="Sign Up").click()
        check("closed registration explained", page.get_by_text("Registration is unavailable").is_visible() and field("username").count() == 0)
        check("mobile sign-in fits", page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
        page.get_by_role("button", name="Sign In", exact=True).first.click()
        fill(username="admin", password="wrong-password"); page.locator("form button:not([type=button])").click()
        page.get_by_text("Wrong username or password").wait_for()
        check("authentication error shown", True)
        fill(password="long-password-1"); page.locator("form button:not([type=button])").click()
        page.get_by_role("button", name="Toggle sidebar").wait_for()
        check("sign in works", True)
        source = {"n": 1, "title": "Example Docs", "url": "https://docs.example.com", "published": "", "preview": "p", "partial": False}
        events = [{"status": "Searching the web…"}, {"sources": [source]}, {"text": "Answer [1]"}, {"notice": "One query failed."}, {"done": True}]
        page.route("**/api/health", lambda r: r.fulfill(json={"ollama": True}))
        page.route("**/api/models", lambda r: r.fulfill(json={"models": ["m"], "default": "m"}))
        page.route("**/api/chat", lambda r: r.fulfill(content_type="text/event-stream", body="".join(f"data: {json.dumps(e)}\n\n" for e in events)))
        page.reload()
        page.get_by_role("button", name="Web search").click(); page.get_by_role("button", name="Research").click()
        check("web toggles", page.get_by_role("button", name="Research").get_attribute("aria-pressed") == "true")
        page.get_by_label("Message").fill("see https://docs.example.com")
        with page.expect_request("**/api/chat") as sent: page.keyboard.press("Enter")
        check("URL sent with web and research", sent.value.post_data_json["web"] and sent.value.post_data_json["research"])
        page.get_by_text("Used online sources").wait_for()
        check("citations and error shown", page.get_by_text("Example Docs").is_visible() and page.get_by_text("One query failed.").is_visible())
        check("mobile chat with sources fits", page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
        page.unroute_all()
        server.terminate(); server.wait(); server = start("open")
        page.context.clear_cookies(); page.goto(URL); page.get_by_role("button", name="Sign Up").click()
        fill(username="bob", email="b@x.io", display_name="Bob", password="long-password-1", confirm="long-password-1")
        page.get_by_role("button", name="Create account").click(); page.get_by_role("button", name="Keep JARVIS").click()
        check("sign up works when enabled", True)
        page.set_viewport_size({"width": 1280, "height": 800}); page.reload(); opener.click()
        check("no Administration for normal users", dialog.get_by_role("button", name="Administration").count() == 0
              and page.evaluate("fetch('/api/admin/users').then(r => r.status)") == 403)
finally:
    server.terminate()
sys.exit(bool(failed))
