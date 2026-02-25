import asyncio
import logging
from typing import Optional, Tuple
from urllib.parse import urlparse

import aiohttp

from .config import Config
from .state import State

SOURCE_ENDPOINT = "https://source.unsplash.com/random"
OFFICIAL_ENDPOINT = "https://api.unsplash.com/photos/random"
NAPI_ENDPOINT = "https://unsplash.com/napi/photos/random"


class UnsplashError(Exception):
    pass


def _tags_query(tags) -> str:
    return ",".join(tag.strip() for tag in tags if tag.strip())


def _api_query(tags) -> str:
    return " ".join(tag.strip() for tag in tags if tag.strip())


def _size_suffix(width: int, height: int) -> str:
    return f"{width}x{height}"


def _with_size(url: str, width: int, height: int) -> str:
    sep = "&" if "?" in url else "?"
    return f"{url}{sep}w={width}&h={height}&fit=crop"


def _is_plus_url(url: Optional[str]) -> bool:
    if not url:
        return False
    host = urlparse(url).netloc.lower()
    return host == "plus.unsplash.com" or host.endswith(".plus.unsplash.com")


def _is_premium_photo(photo: dict) -> bool:
    if bool(photo.get("plus")) or bool(photo.get("premium")):
        return True
    urls = photo.get("urls", {})
    candidates = [
        urls.get("raw"),
        urls.get("full"),
        urls.get("regular"),
        urls.get("small"),
    ]
    return any(_is_plus_url(url) for url in candidates)


async def fetch_image_bytes(
    session: aiohttp.ClientSession,
    config: Config,
    state: State,
    logger: logging.Logger,
) -> Tuple[bytes, Optional[str]]:
    if config.use_official_api and config.unsplash_access_key:
        try:
            return await _fetch_official_api(session, config, state, logger)
        except UnsplashError as exc:
            logger.warning("Official API failed; falling back: %s", exc)
    try:
        return await _fetch_source(session, config)
    except UnsplashError as exc:
        logger.warning("Source endpoint failed; falling back: %s", exc)
        return await _fetch_napi(session, config, state, logger)


async def _fetch_source(
    session: aiohttp.ClientSession, config: Config
) -> Tuple[bytes, Optional[str]]:
    tags = _tags_query(config.tags)
    size = _size_suffix(config.width, config.height)
    url = f"{SOURCE_ENDPOINT}/{size}/?{tags}"

    async with session.get(url, allow_redirects=True) as resp:
        if resp.status != 200:
            raise UnsplashError(f"Unsplash source status {resp.status}")
        if _is_plus_url(str(resp.url)):
            raise UnsplashError("Unsplash source returned premium image")
        data = await resp.read()
    return data, None


async def _fetch_official_api(
    session: aiohttp.ClientSession,
    config: Config,
    state: State,
    logger: logging.Logger,
) -> Tuple[bytes, Optional[str]]:
    headers = {
        "Authorization": f"Client-ID {config.unsplash_access_key}",
        "Accept-Version": "v1",
    }
    query = _api_query(config.tags)

    last_ids = set(state.photo_ids[-50:])
    attempts = 0
    photo_id: Optional[str] = None
    photo_url: Optional[str] = None
    data = None

    while attempts < 12:
        attempts += 1
        params = {"orientation": "landscape", "query": query}
        async with session.get(OFFICIAL_ENDPOINT, headers=headers, params=params) as resp:
            if resp.status != 200:
                raise UnsplashError(f"Unsplash API status {resp.status}")
            data = await resp.json()

        photo_id = data.get("id")
        if photo_id and photo_id in last_ids:
            logger.info("Skipping recently used Unsplash photo id %s", photo_id)
            await asyncio.sleep(0)
            continue
        if _is_premium_photo(data):
            logger.info("Skipping premium/plus Unsplash photo id %s", photo_id)
            await asyncio.sleep(0)
            continue
        urls = data.get("urls", {})
        photo_url = urls.get("raw") or urls.get("full")
        break

    if not photo_url:
        raise UnsplashError("Unsplash API response missing url")

    final_url = _with_size(photo_url, config.width, config.height)
    async with session.get(final_url) as img_resp:
        if img_resp.status != 200:
            raise UnsplashError(f"Unsplash image status {img_resp.status}")
        content = await img_resp.read()

    return content, photo_id


async def _fetch_napi(
    session: aiohttp.ClientSession,
    config: Config,
    state: State,
    logger: logging.Logger,
) -> Tuple[bytes, Optional[str]]:
    query = _api_query(config.tags)
    last_ids = set(state.photo_ids[-50:])

    attempts = 0
    photo_id: Optional[str] = None
    photo_url: Optional[str] = None

    while attempts < 12:
        attempts += 1
        params = {"orientation": "landscape", "query": query}
        async with session.get(NAPI_ENDPOINT, params=params) as resp:
            if resp.status != 200:
                raise UnsplashError(f"Unsplash napi status {resp.status}")
            data = await resp.json()

        photo_id = data.get("id")
        if photo_id and photo_id in last_ids:
            logger.info("Skipping recently used Unsplash photo id %s", photo_id)
            await asyncio.sleep(0)
            continue
        if _is_premium_photo(data):
            logger.info("Skipping premium/plus Unsplash photo id %s", photo_id)
            await asyncio.sleep(0)
            continue

        urls = data.get("urls", {})
        photo_url = urls.get("raw") or urls.get("full")
        break

    if not photo_url:
        raise UnsplashError("Unsplash napi response missing url")

    final_url = _with_size(photo_url, config.width, config.height)
    async with session.get(final_url) as img_resp:
        if img_resp.status != 200:
            raise UnsplashError(f"Unsplash image status {img_resp.status}")
        content = await img_resp.read()

    return content, photo_id
