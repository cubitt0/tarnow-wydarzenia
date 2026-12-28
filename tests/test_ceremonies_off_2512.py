"""Ceremonies start switched off on the calendar, and those that are nothing else stay out of the main feeds (25.12.2026)."""

from datetime import datetime, timedelta
from pathlib import Path

from tarnow_events import pipeline
from tarnow_events.config import Settings
from tarnow_events.models import TZ, Event, SourceRef


def _ev(title, categories, uid):
    return Event(title, datetime.now(TZ).replace(microsecond=0) + timedelta(days=2), SourceRef("x", "x", "https://x.example/"),
                 categories=categories, uid=uid, town="Tarnów", lat=50.0121, lon=20.9858)


def test_main_feeds(tmp_path, monkeypatch):
    monkeypatch.setenv("TE_OUT_DIR", str(tmp_path / "out"))
    monkeypatch.setenv("TE_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(pipeline, "mirror_pictures", lambda *a, **k: {})
    monkeypatch.setattr(pipeline.fbpages, "resolve", lambda *a, **k: None)
    settings = Settings.from_env() if hasattr(Settings, "from_env") else Settings()
    pipeline.write_outputs(settings, [_ev("Msze święte", ["uroczystosci"], "a@x"), _ev("Koncert kolęd", ["koncerty", "uroczystosci"], "b@x")], [], {})
    out = tmp_path / "out"
    for name in ("wszystkie.ics", "tarnow.ics"):
        text = (out / name).read_text()
        assert "Koncert kolęd" in text and "Msze święte" not in text
    own = (out / "kategoria/uroczystosci.ics").read_text()
    assert "Koncert kolęd" in own and "Msze święte" in own


def test_off_by_default():
    page = (Path(pipeline.__file__).parent / "web/kalendarz.html").read_text()
    assert '"konkursy", "uroczystosci"];' in page and 'store.get("off", OFF_AT_START)' in page and 'store.get("uroczystosci-default"' in page
