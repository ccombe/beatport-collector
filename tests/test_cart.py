"""Cart (basket) coverage: api paging/unwrap, resolve_cart, cli handler.

Network is faked with monkeypatch (BeatportClient.get / api+cli seams);
no sockets, no sleeps. Live shape probed 2026-12-06: GET /my/carts/ is a
bare array; items/tracks|releases are paginated {item_id, item} wrappers.
"""

from __future__ import annotations

import csv
import re
from types import SimpleNamespace

import pytest
import requests

from beatport_collector import api as api_mod
from beatport_collector import cli as cli_mod
from beatport_collector.config import CARTS_ENDPOINT
from beatport_collector.types import Cart, Track


def _item(track_id: int) -> dict:
    return {
        "id": 900 + track_id,
        "item_id": track_id,
        "item": {
            "id": track_id,
            "name": f"T{track_id}",
            "artists": [{"id": 7, "name": "A"}],
        },
    }


def _carts() -> list[Cart]:
    return [
        Cart(id=235, name="cart", is_default=True, person_id=1),
        Cart(id=239, name="hold-bin", is_default=False, person_id=1),
        Cart(id=512, name="New Shizz", is_default=False, person_id=1),
    ]


# --- types.Track.from_cart_api ---


def test_from_cart_api_unwraps_item() -> None:
    t = Track.from_cart_api(_item(313))
    assert (t.id, t.name) == (313, "T313")
    assert t.artists[0].name == "A"


def test_from_cart_api_bare_track_fallback() -> None:
    t = Track.from_cart_api({"id": 6, "name": "Bare"})
    assert (t.id, t.name) == (6, "Bare")


# --- api.fetch_carts / resolve_cart ---


def test_fetch_carts_parses_bare_array(monkeypatch) -> None:
    seen: dict = {}

    def fake_get(self, url):
        seen["url"] = url
        return [
            {"id": 235, "name": "cart", "default": True, "person_id": 1},
            {"id": 239, "name": "hold-bin", "default": False, "person_id": 1},
        ]

    monkeypatch.setattr(api_mod.BeatportClient, "get", fake_get)
    carts = api_mod.fetch_carts("tok")
    assert seen["url"] == CARTS_ENDPOINT
    assert [c.name for c in carts] == ["cart", "hold-bin"]
    assert carts[0].is_default is True


def test_resolve_cart_by_id_main_name_default() -> None:
    carts = _carts()
    assert api_mod.resolve_cart(carts, cart_id=512).name == "New Shizz"
    assert api_mod.resolve_cart(carts, main=True).id == 235
    assert api_mod.resolve_cart(carts, name="new shizz").id == 512
    assert api_mod.resolve_cart(carts).name == "cart"


def test_resolve_cart_default_is_not_necessarily_main() -> None:
    carts = [
        Cart(id=1, name="cart", is_default=False, person_id=1),
        Cart(id=2, name="gig", is_default=True, person_id=1),
    ]
    assert api_mod.resolve_cart(carts).name == "gig"
    assert api_mod.resolve_cart(carts, main=True).name == "cart"


@pytest.mark.parametrize(
    "kw",
    [{"cart_id": 999}, {"name": "nope"}, {"main": True}, {}],
)
def test_resolve_cart_no_match_raises(kw) -> None:
    carts = [] if kw == {} else [Cart(id=1, name="only", is_default=False, person_id=1)]
    with pytest.raises(ValueError, match="No matching cart"):
        api_mod.resolve_cart(carts, **kw)


# --- api page fetchers + parsers ---


@pytest.mark.parametrize(
    "call,expected",
    [
        (
            ("tracks", 235),
            "https://api.beatport.com/v4/my/carts/235/items/tracks/?page=2&per_page=50",
        ),
        (
            ("releases", 235),
            "https://api.beatport.com/v4/my/carts/235/items/releases/?page=2&per_page=50",
        ),
    ],
)
def test_fetch_cart_page_url(monkeypatch, call, expected) -> None:
    seen: dict = {}

    def fake_get(self, url):
        seen["url"] = url
        return {"count": 0, "results": []}

    monkeypatch.setattr(api_mod.BeatportClient, "get", fake_get)
    kind, cid = call
    fetch = (
        api_mod.fetch_cart_tracks_page
        if kind == "tracks"
        else api_mod.fetch_cart_releases_page
    )
    assert fetch("tok", cid, 2, 50) == {"count": 0, "results": []}
    assert seen["url"] == expected


def test_fetch_cart_page_none_on_failure(monkeypatch) -> None:
    def boom(self, url):
        raise requests.ConnectionError("down")

    monkeypatch.setattr(api_mod.BeatportClient, "get", boom)
    assert api_mod.fetch_cart_tracks_page("tok", 1) is None
    assert api_mod.fetch_cart_releases_page("tok", 1) is None
    assert api_mod.fetch_release_tracks_page("tok", 1) is None


def test_fetch_release_tracks_page_url(monkeypatch) -> None:
    seen: dict = {}

    def fake_get(self, url):
        seen["url"] = url
        return {"count": 1, "results": [{"id": 5, "name": "X"}]}

    monkeypatch.setattr(api_mod.BeatportClient, "get", fake_get)
    page = api_mod.fetch_release_tracks_page("tok", 99, 1, 10)
    assert seen["url"] == (
        "https://api.beatport.com/v4/catalog/releases/99/tracks/?page=1&per_page=10"
    )
    tracks, total = api_mod.parse_release_tracks_page(page)
    assert ([t.id for t in tracks], total) == ([5], 1)


def test_parse_cart_pages() -> None:
    tracks, total = api_mod.parse_cart_tracks_page({"count": 1, "results": [_item(7)]})
    assert ([t.id for t in tracks], total) == ([7], 1)
    assert api_mod.parse_cart_tracks_page({}) == ([], 0)

    releases, total = api_mod.parse_cart_releases_page(
        {
            "count": 2,
            "results": [
                {
                    "item_id": 100,
                    "item": {"id": 100, "name": "RA", "label": {"id": 1, "name": "L"}},
                },
                {"id": 101, "name": "RB"},
            ],
        }
    )
    assert ([r.id for r in releases], total) == ([100, 101], 2)
    assert releases[0].label is not None and releases[0].label.name == "L"
    assert api_mod.parse_cart_releases_page({}) == ([], 0)
    assert api_mod.parse_release_tracks_page({}) == ([], 0)


# --- apifetch_all_* paging ---


def test_fetch_all_cart_tracks_paginates(monkeypatch) -> None:
    sleeps: list[float] = []
    monkeypatch.setattr(api_mod, "jittered_sleep", lambda d: sleeps.append(d))

    def fake_get(self, url):
        if "?page=2&" in url:
            return {"count": 3, "results": [_item(3)]}
        return {"count": 3, "results": [_item(1), _item(2)]}

    monkeypatch.setattr(api_mod.BeatportClient, "get", fake_get)
    progress: list = []
    tracks = api_mod.fetch_all_cart_tracks(
        "tok",
        235,
        per_page=2,
        delay=0.5,
        progress_callback=lambda *a: progress.append(a),
    )
    assert [t.id for t in tracks] == [1, 2, 3]
    assert sleeps == [0.5]
    assert progress == [(1, 2, 2), (2, 2, 3)]


def test_fetch_all_cart_releases_and_release_tracks(monkeypatch) -> None:
    monkeypatch.setattr(api_mod, "jittered_sleep", lambda d: None)

    def fake_get(self, url):
        if "/catalog/releases/" in url:
            return {"count": 2, "results": [{"id": 8, "name": "bare"}]}
        return {
            "count": 1,
            "results": [{"item_id": 100, "item": {"id": 100, "name": "RA"}}],
        }

    monkeypatch.setattr(api_mod.BeatportClient, "get", fake_get)
    assert [r.id for r in api_mod.fetch_all_cart_releases("tok", 235)] == [100]
    assert [t.id for t in api_mod.fetch_all_release_tracks("tok", 100)] == [8]


def test_fetch_all_cart_tracks_first_page_failure(monkeypatch) -> None:
    monkeypatch.setattr(api_mod, "fetch_cart_tracks_page", lambda *a, **k: None)
    with pytest.raises(RuntimeError, match="page 1"):
        api_mod.fetch_all_cart_tracks("tok", 235)


def test_fetch_all_cart_tracks_stops_on_null_page(monkeypatch) -> None:
    monkeypatch.setattr(api_mod, "jittered_sleep", lambda d: None)
    pages = {1: {"count": 4, "results": [_item(1), _item(2)]}, 2: None}
    monkeypatch.setattr(
        api_mod, "fetch_cart_tracks_page", lambda tok, cid, pg=1, pp=100: pages[pg]
    )
    tracks = api_mod.fetch_all_cart_tracks("tok", 235, per_page=2)
    assert [t.id for t in tracks] == [1, 2]


# --- cli: parser, token, handler ---


def _cart_ns(**kw) -> object:
    base = {
        "list": False,
        "main": False,
        "cart_id": None,
        "cart_name": None,
        "output": None,
        "delay": 2.0,
        "token": None,
        "username": None,
        "password": None,
    }
    base.update(kw)
    return SimpleNamespace(**base)


def test_cart_parser_defaults_and_conflict() -> None:
    args = cli_mod.build_parser().parse_args(["cart", "--list"])
    assert (args.command, args.list, args.main, args.delay) == (
        "cart",
        True,
        False,
        2.0,
    )
    with pytest.raises(SystemExit):
        cli_mod.build_parser().parse_args(["cart", "--main", "--cart-id", "1"])


def test_cart_token_precedence(monkeypatch) -> None:
    monkeypatch.setattr(cli_mod, "_get_token", lambda args: "login-tok")
    monkeypatch.delenv("BP_TOKEN", raising=False)
    assert cli_mod._cart_token(_cart_ns(token="flag-tok")) == "flag-tok"
    monkeypatch.setenv("BP_TOKEN", "env-tok")
    assert cli_mod._cart_token(_cart_ns(token="flag-tok")) == "flag-tok"
    assert cli_mod._cart_token(_cart_ns()) == "env-tok"
    monkeypatch.delenv("BP_TOKEN")
    assert cli_mod._cart_token(_cart_ns()) == "login-tok"


def test_build_cart_filename() -> None:
    name = cli_mod.build_cart_filename(235)
    assert re.fullmatch(r"beatport_cart_235_\d{8}_\d{6}\.csv", name)


def _fake_cart_world(monkeypatch, tmp_path):
    sleeps: list[float] = []
    monkeypatch.setattr(cli_mod, "_cart_token", lambda args: "tok")
    monkeypatch.setattr(cli_mod, "fetch_carts", lambda token: _carts())
    monkeypatch.setattr(
        cli_mod,
        "fetch_all_cart_tracks",
        lambda token, cid, progress_callback=None: [
            Track(id=1, name="A"),
            Track(id=2, name="B"),
        ],
    )
    monkeypatch.setattr(
        cli_mod,
        "fetch_all_cart_releases",
        lambda token, cid: [
            SimpleNamespace(id=100, name="Rel A"),
            SimpleNamespace(id=101, name="Rel B"),
        ],
    )

    def fake_release_tracks(token, rid, delay=2.0):
        if rid == 100:
            return [Track(id=2, name="B dup"), Track(id=3, name="C")]
        return [Track(id=4, name="D")]

    monkeypatch.setattr(cli_mod, "fetch_all_release_tracks", fake_release_tracks)
    monkeypatch.setattr(cli_mod, "jittered_sleep", lambda d: sleeps.append(d))
    return sleeps


def test_handle_cart_download_expands_releases(monkeypatch, tmp_path, capsys) -> None:
    sleeps = _fake_cart_world(monkeypatch, tmp_path)
    out = str(tmp_path / "basket.csv")
    rc = cli_mod.handle_cart(_cart_ns(main=True, output=out, delay=0.25))
    assert rc == 0
    assert sleeps == [0.25, 0.25]
    with open(out, encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    assert [r["Track ID"] for r in rows] == ["1", "2", "3", "4"]
    text = capsys.readouterr().out
    assert "Cart 235 (cart)" in text
    assert "2 direct tracks + 2 releases (+2 tracks)" in text


def test_run_cart_default_output_path(monkeypatch, tmp_path) -> None:
    _fake_cart_world(monkeypatch, tmp_path)
    monkeypatch.setattr(cli_mod, "DEFAULT_OUTPUT_DIR", str(tmp_path))
    monkeypatch.setattr(cli_mod, "fetch_all_cart_releases", lambda token, cid: [])
    out = cli_mod.run_cart("tok", delay=0.1)
    assert out.startswith(str(tmp_path))
    with open(out, encoding="utf-8", newline="") as f:
        assert len(list(csv.DictReader(f))) == 2


def test_handle_cart_list(monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli_mod, "_cart_token", lambda args: "tok")
    monkeypatch.setattr(
        cli_mod,
        "fetch_carts",
        lambda token: [
            Cart(id=1, name="cart", is_default=True, person_id=9),
            Cart(id=2, name="hold-bin", is_default=False, person_id=9),
            Cart(id=3, name="mine", is_default=True, person_id=9),
        ],
    )
    assert cli_mod.handle_cart(_cart_ns(list=True)) == 0
    text = capsys.readouterr().out
    assert "1  cart (default) (main)" in text
    assert "2  hold-bin" in text
    assert "3  mine (default)" in text


def _http_error(status: int) -> requests.HTTPError:
    e = requests.HTTPError(f"{status}")
    e.response = SimpleNamespace(status_code=status)  # type: ignore[assignment]
    return e


def test_handle_cart_403_explains_store_token(monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli_mod, "_cart_token", lambda args: "tok")

    def forbidden(token):
        raise _http_error(403)

    monkeypatch.setattr(cli_mod, "fetch_carts", forbidden)
    assert cli_mod.handle_cart(_cart_ns(list=True)) == 2
    text = capsys.readouterr().out
    assert "403" in text and "BP_TOKEN" in text


def test_handle_cart_non_403_http_error_propagates(monkeypatch) -> None:
    monkeypatch.setattr(cli_mod, "_cart_token", lambda args: "tok")

    def broken(token):
        raise _http_error(500)

    monkeypatch.setattr(cli_mod, "fetch_carts", broken)
    with pytest.raises(requests.HTTPError):
        cli_mod.handle_cart(_cart_ns(list=True))


def test_handle_cart_unknown_cart_is_misuse(monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli_mod, "_cart_token", lambda args: "tok")
    monkeypatch.setattr(cli_mod, "fetch_carts", lambda token: _carts())
    assert cli_mod.handle_cart(_cart_ns(cart_id=999)) == 1
    assert "No matching cart" in capsys.readouterr().out
