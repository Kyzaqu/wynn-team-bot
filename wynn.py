"""Small client for the Wynncraft v3 API (https://docs.wynncraft.com)."""
import asyncio
import logging
import re
from urllib.parse import quote

import aiohttp

BASE = "https://api.wynncraft.com/v3"
UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
log = logging.getLogger("wynn")


class WynnError(Exception):
    pass


class PlayerNotFound(WynnError):
    pass


class AmbiguousPlayer(WynnError):
    """The username matched several accounts; the response lists their UUIDs."""

    def __init__(self, uuids):
        super().__init__("Several players match that name")
        self.uuids = uuids


def _find_uuids(obj, found=None):
    found = found if found is not None else []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if isinstance(k, str) and UUID_RE.match(k) and k not in found:
                found.append(k)
            _find_uuids(v, found)
    elif isinstance(obj, list):
        for v in obj:
            _find_uuids(v, found)
    return found


def parse_player(data: dict) -> dict:
    chars = {}
    for cuuid, c in (data.get("characters") or {}).items():
        if not isinstance(c, dict):
            continue
        chars[cuuid] = {
            "class": (c.get("reskin") or c.get("type") or "?").title(),
            "nickname": c.get("nickname"),
            "level": c.get("level"),
            "xp": c.get("xp"),
            "xp_percent": c.get("xpPercent") or 0,
        }
    restrictions = data.get("restrictions") or {}
    hidden = bool(restrictions.get("characterDataAccess") or restrictions.get("mainAccess"))
    return {
        "uuid": data.get("uuid"),
        "username": data.get("username"),
        "online": bool(data.get("online")),
        "server": data.get("server"),
        "guild": (data.get("guild") or {}).get("name"),
        "characters": chars,
        # Treat a player as hidden if their privacy rules block character data.
        "visible": not hidden and any(c["xp"] is not None for c in chars.values()),
    }


class WynnAPI:
    def __init__(self, token=None):
        self.token = token
        self._session = None

    async def _get_session(self):
        if self._session is None or self._session.closed:
            headers = {"User-Agent": "WynnTeamCompetitionBot/1.0"}
            if self.token:
                headers["Authorization"] = f"Bearer {self.token}"
            self._session = aiohttp.ClientSession(
                headers=headers, timeout=aiohttp.ClientTimeout(total=20)
            )
        return self._session

    async def close(self):
        if self._session and not self._session.closed:
            await self._session.close()

    async def get_player(self, name_or_uuid: str) -> dict:
        url = f"{BASE}/player/{quote(name_or_uuid)}?fullResult"
        for _ in range(3):
            session = await self._get_session()
            try:
                async with session.get(url) as r:
                    if r.status == 429:
                        wait = float(r.headers.get("RateLimit-Reset", "30") or 30)
                        log.warning("Rate limited, waiting %.0fs", wait)
                        await asyncio.sleep(min(wait, 60) + 1)
                        continue
                    if r.status == 404:
                        raise PlayerNotFound(name_or_uuid)
                    if r.status == 300:
                        raise AmbiguousPlayer(_find_uuids(await r.json(content_type=None)))
                    if r.status >= 500:
                        await asyncio.sleep(5)
                        continue
                    if r.status != 200:
                        raise WynnError(f"Wynncraft API answered HTTP {r.status}")
                    return parse_player(await r.json(content_type=None))
            except aiohttp.ClientError as e:
                log.warning("Request failed: %s", e)
                await asyncio.sleep(5)
        raise WynnError("The Wynncraft API is not responding right now")
