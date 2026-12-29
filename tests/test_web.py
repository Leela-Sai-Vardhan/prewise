from __future__ import annotations

from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "web"


def _scripts() -> str:
    files = [WEB / "app.js", *sorted((WEB / "js").rglob("*.js"))]
    return "\n".join(path.read_text(encoding="utf-8") for path in files)


def test_web_assets_exist_and_index_links_them() -> None:
    html = (WEB / "index.html").read_text(encoding="utf-8")
    script = (WEB / "app.js").read_text(encoding="utf-8")
    styles = (WEB / "styles.css").read_text(encoding="utf-8")
    assert 'href="styles.css?v=' in html
    assert 'src="app.js?v=' in html
    assert 'type="module"' in html
    assert "Prewise Lead Automation" in html
    assert 'id="nav"' in html
    assert 'id="view"' in html
    assert 'id="drawer"' in html
    assert 'id="modal"' in html
    assert len(script) > 1000
    assert len(styles) > 1000


def test_web_icons_and_manifest_are_wired() -> None:
    html = (WEB / "index.html").read_text(encoding="utf-8")
    assert 'href="assets/favicon-32x32.png"' in html
    assert 'href="assets/apple-touch-icon.png"' in html
    assert 'href="site.webmanifest"' in html
    assert 'src="assets/logo.png"' in html
    for name in ("favicon-16x16.png", "favicon-32x32.png", "apple-touch-icon.png", "icon-192.png", "icon-512.png", "logo.png"):
        assert (WEB / "assets" / name).exists()
    assert '"src": "assets/icon-192.png"' in (WEB / "site.webmanifest").read_text(encoding="utf-8")


def test_web_h_builds_svg_in_svg_namespace() -> None:
    core = (WEB / "js" / "core.js").read_text(encoding="utf-8")
    assert "http://www.w3.org/2000/svg" in core
    assert "document.createElementNS(SVG_NS, tag)" in core


def test_web_renders_untrusted_data_safely_without_admin_token_gate() -> None:
    script = _scripts()
    assert "innerHTML" not in script
    assert "outerHTML" not in script
    assert "insertAdjacentHTML" not in script
    assert "document.write" not in script
    assert "eval(" not in script
    assert "sessionStorage" not in script
    assert "localStorage.setItem(API_STORAGE_KEY" in script
    assert "adminToken" not in script
    assert "X-Admin-Token" not in script
    assert "authGate" not in script


def test_web_presets_cover_instagram_event_types_and_demo_controls() -> None:
    script = _scripts()
    for event_type in ("instagram_dm", "instagram_comment", "instagram_lead_form"):
        assert event_type in script
    for endpoint in ("/webhooks/leads", "/admin/leads", "/admin/review", "/admin/tick", "/admin/clock/fast-forward"):
        assert endpoint in script


def test_web_navigation_covers_all_console_pages() -> None:
    scripts = _scripts()
    for page_id, title in (
        ("overview", "Overview"),
        ("leads", "Leads"),
        ("review", "Human Review"),
        ("conversations", "Conversations"),
        ("automation", "Automation"),
        ("analytics", "Analytics"),
        ("evaluation", "Evaluation"),
        ("audit", "Audit Log"),
        ("settings", "Settings"),
        ("demo", "Demo & Capture"),
    ):
        assert f'id: "{page_id}"' in scripts
        assert f'title: "{title}"' in scripts
    for page in ("overview", "leads", "review", "conversations", "automation", "analytics", "evaluation", "audit", "settings", "demo"):
        assert (WEB / "js" / "pages" / f"{page}.js").exists()
    assert (WEB / "data" / "evaluation.json").exists()


def test_web_dom_helpers_and_imports_are_safe() -> None:
    core = (WEB / "js" / "core.js").read_text(encoding="utf-8")
    assert "key.slice(2).toLowerCase()" in core
    assert 'new URLSearchParams(location.search).get("api")' in core

    scripts = _scripts()
    assert "${timeEl(" not in scripts

    for page in ("demo.js", "leads.js"):
        src = (WEB / "js" / "pages" / page).read_text(encoding="utf-8")
        assert "fill(" in src
        assert "fill," in src or "fill " in src


def test_web_theme_toggle_and_dark_tokens_are_wired() -> None:
    html = (WEB / "index.html").read_text(encoding="utf-8")
    script = (WEB / "app.js").read_text(encoding="utf-8")
    styles = (WEB / "styles.css").read_text(encoding="utf-8")
    charts = (WEB / "js" / "charts.js").read_text(encoding="utf-8")
    assert 'id="themeToggle"' in html
    assert "prewise_theme" in html
    assert "prewise_theme" in script
    assert "localStorage.setItem(THEME_KEY" in script
    assert ':root[data-theme="dark"]' in styles
    assert "--chart-brand:" in styles
    assert "var(--chart-" in charts
    assert "prefers-reduced-motion" in styles
    assert "skeleton-row" in styles
