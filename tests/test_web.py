from __future__ import annotations

from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "web"


def test_web_assets_exist_and_index_links_them() -> None:
    html = (WEB / "index.html").read_text(encoding="utf-8")
    script = (WEB / "app.js").read_text(encoding="utf-8")
    styles = (WEB / "styles.css").read_text(encoding="utf-8")
    assert 'href="styles.css"' in html
    assert 'src="app.js"' in html
    assert "Prewise Lead Automation" in html
    assert "leadsContainer" in html
    assert "reviewContainer" in html
    assert len(script) > 1000
    assert len(styles) > 1000


def test_web_renders_untrusted_data_safely_and_keeps_admin_token_in_memory() -> None:
    script = (WEB / "app.js").read_text(encoding="utf-8")
    assert "innerHTML" not in script
    assert "outerHTML" not in script
    assert "insertAdjacentHTML" not in script
    assert "document.write" not in script
    assert "eval(" not in script
    assert "sessionStorage" not in script
    assert "localStorage.setItem(API_STORAGE_KEY" in script
    assert "adminToken" in script


def test_web_presets_cover_instagram_event_types_and_demo_controls() -> None:
    script = (WEB / "app.js").read_text(encoding="utf-8")
    for event_type in ("instagram_dm", "instagram_comment", "instagram_lead_form"):
        assert event_type in script
    for endpoint in ("/webhooks/leads", "/admin/leads", "/admin/review", "/admin/tick", "/admin/clock/fast-forward"):
        assert endpoint in script
