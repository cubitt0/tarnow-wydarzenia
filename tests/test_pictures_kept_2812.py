"""A picture the proxy fetched is good however old, and is asked for once (28.12.2026)."""

import json
import zipfile

import pytest

from tarnow_events import http
from test_proxy_bundle import SOURCE, bundled, day, sign, wanted  # noqa: F401 - bundled is a fixture

PICTURE = "https://kultura.example/media/plakat.jpg"


def picture_zip(path, days, content_type="image/jpeg", url=PICTURE):
    import hashlib
    body = b"\xff\xd8plakat"
    raw = json.dumps({"v": 1, "made": f"{day()}T11:00:00+01:00", "entries": [{
        "url": url, "final_url": url, "status": 200, "content_type": content_type, "via": "http",
        "fetched": f"{day(days)}T10:00:00+01:00", "file": "0.bin", "sha256": hashlib.sha256(body).hexdigest()}]}).encode()
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("0.bin", body)
        z.writestr("index.json", raw)
        z.writestr("index.sig", sign("bundle", raw))


def test_an_old_picture_is_used_and_not_asked_for(bundled):  # noqa: F811
    tmp, seen = bundled
    picture_zip(tmp / "bundle" / "b.zip", 40)
    assert http.proxy_has(PICTURE)
    assert http.from_proxy(PICTURE, render=False).content == b"\xff\xd8plakat"
    assert not seen
    http.write_wanted(tmp / "w.json")
    assert [w["url"] for w in wanted(tmp)] == [SOURCE]


def test_a_picture_asked_for_by_an_earlier_build_leaves_the_list_once_it_came(bundled):  # noqa: F811
    tmp, _ = bundled
    http.want(PICTURE)
    http.write_wanted(tmp / "w.json")
    assert PICTURE in [w["url"] for w in wanted(tmp)]
    http._bundle_info = None
    picture_zip(tmp / "bundle" / "b.zip", 5)
    http.write_wanted(tmp / "w.json")
    assert [w["url"] for w in wanted(tmp)] == [SOURCE]


@pytest.mark.parametrize("content_type", ["text/html", ""])
def test_an_old_page_is_still_too_old(bundled, content_type):  # noqa: F811
    tmp, _ = bundled
    picture_zip(tmp / "bundle" / "b.zip", http.BUNDLE_MAX_AGE_DAYS + 1, content_type)
    assert not http.proxy_has(PICTURE)
    assert http.from_proxy(PICTURE, render=False) is None
    http.write_wanted(tmp / "w.json")
    assert PICTURE in [w["url"] for w in wanted(tmp)]
