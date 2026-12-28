"""The day's AI count belongs to the key that made the requests: a new key starts from 0 (28.12.2026)."""
import json
from datetime import date
from types import SimpleNamespace

from tarnow_events.ai import Gemini


def _gemini(tmp_path, key):
    return Gemini(SimpleNamespace(gemini_api_key=key, gemini_models=["m"], gemini_desc_models=[], gemini_desc_fallback=[],
                                  ai_max_calls=9, ai_daily_limit=2, ai_desc_daily_limit=2, ai_aud_daily_limit=2,
                                  cache_dir=tmp_path))


def test_a_new_key_starts_from_zero(tmp_path):
    old = _gemini(tmp_path, "old-key")
    for kind in ("calls", "calls", "desc", "aud", "info"):
        old._count_call(kind)
    assert not old.budget_left()
    assert _gemini(tmp_path, "old-key").calls_today() == 2  # the same key's next run goes on counting
    new = _gemini(tmp_path, "new-key")
    assert new.calls_today() == 0 and new.budget_left()
    new._count_call()
    kept = json.loads((tmp_path / "ai" / "usage.json").read_text())
    assert kept["calls"] == 1 and not {"desc", "aud", "info"} & kept.keys()
    assert "new-key" not in json.dumps(kept)


def test_a_count_from_before_this_change_is_dropped(tmp_path):
    (tmp_path / "ai").mkdir()
    (tmp_path / "ai" / "usage.json").write_text(json.dumps({"date": date.today().isoformat(), "calls": 300}))
    assert _gemini(tmp_path, "k").calls_today() == 0
