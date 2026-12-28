"""An answer without text: nothing is taken from it, and the log says why Google gave none."""
import httpx
import pytest

from tarnow_events.ai import why_no_answer
from tarnow_events import ai


@pytest.mark.parametrize("body, why", [
    ({"candidates": [{"content": {"role": "model"}, "finishReason": "RECITATION"}]}, " (RECITATION)"),
    ({"promptFeedback": {"blockReason": "SAFETY"}}, " (SAFETY)"),
    ({"candidates": []}, ""),
    ([], ""),
])
def test_reason(body, why):
    assert why_no_answer(httpx.Response(200, json=body)) == why


def test_an_empty_answer_is_none_and_logged_with_its_reason(caplog):
    cls = next(c for c in vars(ai).values() if isinstance(c, type) and "_parse" in vars(c))
    resp = httpx.Response(200, json={"candidates": [{"content": {"role": "model"}, "finishReason": "MAX_TOKENS"}]})
    assert cls._parse("m", resp) is None
    assert "'parts' (MAX_TOKENS)" in caplog.text
