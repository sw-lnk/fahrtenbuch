"""Footer with the operator of the site, configured via FB_OPERATOR_* (fictitious data)."""

from __future__ import annotations

import pytest
from nicegui import ui

from fahrtenbuch.settings import Settings


@pytest.fixture
def settings(tmp_path):
    """Overrides the conftest fixture: settings with operator details."""
    return Settings(
        data_dir=tmp_path,
        cookie_secure=False,
        operator_name="Freiwillige Feuerwehr Musterstadt",
        operator_address="Musterstraße 1, 12345 Musterstadt",
        operator_contact="info@example.de",
        operator_url="https://www.example.de/wehr",
    )


async def test_footer_on_login_and_pages(ui_user):
    anonymous = await ui_user()
    await anonymous.open("/login")
    await anonymous.should_see("Betreiber: Freiwillige Feuerwehr Musterstadt")
    r = await anonymous.http_client.get("/login")
    assert "Musterstraße 1, 12345 Musterstadt" in r.text
    user = await ui_user("fahrer")
    r = await user.http_client.get("/v/99")  # error pages have the footer too
    assert r.status_code == 404 and "Freiwillige Feuerwehr Musterstadt" in r.text
    await user.open("/")
    await user.should_see("Musterstraße 1, 12345 Musterstadt")
    links = {link.props["href"] for link in user.find(kind=ui.link).elements}
    assert {"mailto:info@example.de", "https://www.example.de/wehr"} <= links
    await user.should_see("www.example.de")


def test_operator_settings_from_env(monkeypatch):
    monkeypatch.setenv("FB_OPERATOR_NAME", " FF Musterstadt ")
    monkeypatch.setenv("FB_OPERATOR_URL", "https://www.example.de")
    s = Settings.from_env()
    assert (s.operator_name, s.operator_url) == ("FF Musterstadt", "https://www.example.de")
    monkeypatch.setenv("FB_OPERATOR_URL", "javascript:alert(1)")
    with pytest.raises(ValueError, match="FB_OPERATOR_URL"):
        Settings.from_env()
