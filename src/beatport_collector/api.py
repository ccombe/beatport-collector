"""Beatport API client for downloads and carts using direct HTTP requests."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

import requests

from beatport_collector.config import (
    API_BASE,
    CARTS_ENDPOINT,
    DEFAULT_PER_PAGE,
    DOWNLOADS_ENDPOINT,
)
from beatport_collector.http_client import BeatportClient, jittered_sleep
from beatport_collector.types import Cart, DownloadPage, Release, Track

__all__ = [
    "BeatportClient",
    "fetch_all_cart_releases",
    "fetch_all_cart_tracks",
    "fetch_all_downloads",
    "fetch_all_release_tracks",
    "fetch_cart_releases_page",
    "fetch_cart_tracks_page",
    "fetch_carts",
    "fetch_downloads_page",
    "fetch_release_tracks_page",
    "jittered_sleep",
    "parse_cart_releases_page",
    "parse_cart_tracks_page",
    "parse_downloads_page",
    "parse_release_tracks_page",
    "resolve_cart",
]

logger = logging.getLogger(__name__)


def fetch_downloads_page(
    token: str,
    page_number: int = 1,
    per_page: int = DEFAULT_PER_PAGE,
) -> dict[str, Any] | None:
    """Fetch a single page from the /v4/my/downloads/ API (None on failure)."""
    url = f"{DOWNLOADS_ENDPOINT}?page={page_number}&per_page={per_page}"
    try:
        return BeatportClient(token).get(url)
    except requests.RequestException as e:
        logger.warning("API failed for page %d: %s", page_number, e)
        return None


def parse_downloads_page(raw: dict[str, Any]) -> DownloadPage:
    """Parse raw API response into a DownloadPage."""
    results_raw = raw.get("results", [])
    tracks = [Track.from_downloads_api(item) for item in results_raw]
    return DownloadPage(
        count=raw.get("count", 0),
        page=raw.get("page", "1/1"),
        per_page=raw.get("per_page", DEFAULT_PER_PAGE),
        results=tracks,
        next_url=raw.get("next"),
        previous_url=raw.get("previous"),
    )


def fetch_all_downloads(
    token: str,
    per_page: int = DEFAULT_PER_PAGE,
    start_page: int = 1,
    delay: float = 5.0,
    max_pages: int | None = None,
    progress_callback: Callable[..., None] | None = None,
) -> tuple[list[Track], int]:
    """Fetch pages from the downloads API with jittered delays.

    Returns (tracks, last_fetched_page_number).
    Stops when all pages are fetched, max_pages is hit, or the API returns null.
    """
    first = fetch_downloads_page(token, page_number=1, per_page=per_page)
    if not first:
        raise RuntimeError("Failed to fetch page 1 from downloads API.")

    parsed_first = parse_downloads_page(first)
    all_tracks = list(parsed_first.results)
    total_count = parsed_first.count
    total_pages = max(1, (total_count + per_page - 1) // per_page)
    page_limit = (
        min(total_pages, start_page - 1 + max_pages) if max_pages else total_pages
    )

    if progress_callback:
        progress_callback(1, total_pages, len(all_tracks))

    for pg in range(2, page_limit + 1):
        if pg < start_page:
            continue
        jittered_sleep(delay)
        raw = fetch_downloads_page(token, page_number=pg, per_page=per_page)
        if not raw:
            logger.warning("Failed to fetch page %d. Stopping.", pg)
            break
        parsed = parse_downloads_page(raw)
        all_tracks.extend(parsed.results)
        if progress_callback:
            progress_callback(pg, total_pages, len(all_tracks))

    if max_pages and page_limit < total_pages:
        logger.info(
            "Reached session page limit (%d), stopped at page %d/%d.",
            max_pages,
            page_limit,
            total_pages,
        )

    return all_tracks, page_limit


# --- Carts (baskets) -------------------------------------------------------
# Undocumented in the public spec (117 paths, no cart route): probed live,
# /v4/my/carts/ answers 403 to the docs-app token (app:docs) and 200 to a
# store token (app:prostore, from a logged-in browser session). The list
# endpoint returns a bare array; tracks/releases are paginated envelopes
# of {item_id, item: {<Track|Release>}} wrappers, like playlists.


def fetch_carts(token: str) -> list[Cart]:
    """List the account's carts (bare array, not a paginated envelope)."""
    raw: Any = BeatportClient(token).get(CARTS_ENDPOINT)
    return [Cart.from_dict(c) for c in raw]


def resolve_cart(
    carts: list[Cart],
    cart_id: int | None = None,
    name: str | None = None,
    main: bool = False,
) -> Cart:
    """Pick one cart: by id, else the main cart, else by name, else default.

    The main cart is the unrenamable one literally named "cart"; it is only
    the default until another cart is set as default, so they differ.
    """
    cart = next((c for c in carts if c.id == cart_id), None)
    if cart is None and main:
        cart = next((c for c in carts if c.name == "cart"), None)
    if cart is None and name is not None:
        cart = next((c for c in carts if c.name.casefold() == name.casefold()), None)
    if cart is None and cart_id is None and name is None and not main:
        cart = next((c for c in carts if c.is_default), None)
    if cart is None:
        available = ", ".join(f"{c.id} ({c.name})" for c in carts) or "none"
        raise ValueError(f"No matching cart. Available carts: {available}")
    return cart


def _paged(
    fetch_page: Callable[[int], dict[str, Any] | None],
    parse_page: Callable[[dict[str, Any]], tuple[list[Any], int]],
    per_page: int,
    delay: float,
    progress_callback: Callable[..., None] | None = None,
) -> list[Any]:
    """Every page via fetch_page/parse_page; stops at a failed page."""
    first = fetch_page(1)
    if not first:
        raise RuntimeError("Failed to fetch page 1.")
    items, total = parse_page(first)
    total_pages = max(1, (total + per_page - 1) // per_page)
    if progress_callback:
        progress_callback(1, total_pages, len(items))
    for pg in range(2, total_pages + 1):
        jittered_sleep(delay)
        raw = fetch_page(pg)
        if not raw:
            logger.warning("Failed to fetch page %d. Stopping.", pg)
            break
        more, _total = parse_page(raw)
        items.extend(more)
        if progress_callback:
            progress_callback(pg, total_pages, len(items))
    return items


def _cart_page(
    token: str, cart_id: int, kind: str, page_number: int, per_page: int
) -> dict[str, Any] | None:
    url = f"{CARTS_ENDPOINT}{cart_id}/items/{kind}/?page={page_number}&per_page={per_page}"
    try:
        return BeatportClient(token).get(url)
    except requests.RequestException as e:
        logger.warning(
            "API failed for cart %d %s page %d: %s", cart_id, kind, page_number, e
        )
        return None


def fetch_cart_tracks_page(
    token: str, cart_id: int, page_number: int = 1, per_page: int = DEFAULT_PER_PAGE
) -> dict[str, Any] | None:
    """One page of a cart's direct track items (None on failure)."""
    return _cart_page(token, cart_id, "tracks", page_number, per_page)


def fetch_cart_releases_page(
    token: str, cart_id: int, page_number: int = 1, per_page: int = DEFAULT_PER_PAGE
) -> dict[str, Any] | None:
    """One page of a cart's release items (None on failure)."""
    return _cart_page(token, cart_id, "releases", page_number, per_page)


def parse_cart_tracks_page(raw: dict[str, Any]) -> tuple[list[Track], int]:
    """Unwrap a cart-tracks page into (tracks, total_count)."""
    tracks = [Track.from_cart_api(item) for item in raw.get("results", [])]
    return tracks, raw.get("count", 0)


def parse_cart_releases_page(raw: dict[str, Any]) -> tuple[list[Release], int]:
    """Unwrap a cart-releases page into (releases, total_count)."""
    releases = [
        Release.from_dict(item.get("item") or item) for item in raw.get("results", [])
    ]
    return releases, raw.get("count", 0)


def fetch_all_cart_tracks(
    token: str,
    cart_id: int,
    per_page: int = DEFAULT_PER_PAGE,
    delay: float = 5.0,
    progress_callback: Callable[..., None] | None = None,
) -> list[Track]:
    """Every direct track in a cart, paged."""
    return _paged(
        lambda pg: fetch_cart_tracks_page(token, cart_id, pg, per_page),
        parse_cart_tracks_page,
        per_page,
        delay,
        progress_callback,
    )


def fetch_all_cart_releases(
    token: str,
    cart_id: int,
    per_page: int = DEFAULT_PER_PAGE,
    delay: float = 5.0,
    progress_callback: Callable[..., None] | None = None,
) -> list[Release]:
    """Every release in a cart, paged (expand via fetch_all_release_tracks)."""
    return _paged(
        lambda pg: fetch_cart_releases_page(token, cart_id, pg, per_page),
        parse_cart_releases_page,
        per_page,
        delay,
        progress_callback,
    )


def fetch_release_tracks_page(
    token: str, release_id: int, page_number: int = 1, per_page: int = DEFAULT_PER_PAGE
) -> dict[str, Any] | None:
    """One page of a catalog release's tracks (bare tracks, None on failure)."""
    url = f"{API_BASE}/catalog/releases/{release_id}/tracks/?page={page_number}&per_page={per_page}"
    try:
        return BeatportClient(token).get(url)
    except requests.RequestException as e:
        logger.warning(
            "API failed for release %d page %d: %s", release_id, page_number, e
        )
        return None


def parse_release_tracks_page(raw: dict[str, Any]) -> tuple[list[Track], int]:
    """Parse a release-tracks page into (tracks, total_count)."""
    tracks = [Track.from_downloads_api(item) for item in raw.get("results", [])]
    return tracks, raw.get("count", 0)


def fetch_all_release_tracks(
    token: str,
    release_id: int,
    per_page: int = DEFAULT_PER_PAGE,
    delay: float = 5.0,
    progress_callback: Callable[..., None] | None = None,
) -> list[Track]:
    """Every track on one catalog release, paged."""
    return _paged(
        lambda pg: fetch_release_tracks_page(token, release_id, pg, per_page),
        parse_release_tracks_page,
        per_page,
        delay,
        progress_callback,
    )
