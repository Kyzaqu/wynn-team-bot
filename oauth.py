"""Wynncraft OAuth2 sign-in, used only to prove which Minecraft account a Discord user owns.

Flow: the bot builds a sign-in link (with a random `state` and a PKCE challenge), the player approves
on wynncraft.com, Wynncraft sends them back with a one-time `code`, and the bot exchanges that code
and reads GET /oauth/me to see which Minecraft accounts belong to them.
The access token is used once and then thrown away; nothing about the player's account is stored.
Docs: https://docs.wynncraft.com/oauth2/authorizing-an-application
"""
import base64
import hashlib
import secrets
import time
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import aiohttp

import config

TOKEN_URL = "https://api.wynncraft.com/v3/oauth/token"
ME_URL = "https://api.wynncraft.com/v3/oauth/me"
OWN_PARAMS = {"state", "code_challenge", "code_challenge_method", "code_challenge_type"}


class OAuthError(Exception):
    pass


def pkce_pair():
    verifier = secrets.token_urlsafe(64)  # 86 characters, within PKCE's 43-128
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


class WynnOAuth:
    def __init__(self, generated_url=None, secret=None, client_id=None, redirect_uri=None, web_port=None):
        generated_url = config.WYNN_OAUTH_URL if generated_url is None else generated_url
        self.secret = config.WYNN_OAUTH_SECRET if secret is None else secret
        self.web_port = config.OAUTH_WEB_PORT if web_port is None else web_port
        self.pending = {}  # state -> sign-in attempt
        self.enabled = False
        if not generated_url:
            return
        parts = urlsplit(generated_url)
        params = {k: v for k, v in parse_qsl(parts.query) if k not in OWN_PARAMS}
        self.client_id = (client_id or config.WYNN_OAUTH_CLIENT_ID or params.get("client_id", "")).strip()
        self.redirect_uri = (redirect_uri or config.WYNN_OAUTH_REDIRECT_URI or params.get("redirect_uri", "")).strip()
        if not self.client_id or not self.redirect_uri:
            raise SystemExit("WYNN_OAUTH_URL is set but no client_id/redirect_uri was found in it. "
                             "Set WYNN_OAUTH_CLIENT_ID and WYNN_OAUTH_REDIRECT_URI in .env.")
        params["client_id"] = self.client_id
        params["redirect_uri"] = self.redirect_uri
        params.setdefault("response_type", "code")
        params.setdefault("scope", "identify")
        self._base = parts
        self._params = params
        self.enabled = True

    @property
    def automatic(self) -> bool:
        """True when the bot receives sign-ins itself; False when players paste a code."""
        return self.enabled and self.web_port > 0

    # --- starting a sign-in ---
    def start(self, discord_id: int, guild_id: int | None, purpose: str, team_id=None, interaction=None) -> str:
        """Create a sign-in link for one Discord user. purpose: 'join' or 'verify'."""
        self._cleanup()
        for state in [s for s, p in self.pending.items() if p["discord_id"] == discord_id]:
            del self.pending[state]  # only the newest link works
        state = secrets.token_urlsafe(24)
        verifier, challenge = pkce_pair()
        self.pending[state] = {"state": state, "discord_id": discord_id, "guild_id": guild_id, "purpose": purpose,
                               "team_id": team_id, "verifier": verifier, "created": time.time(),
                               "interaction": interaction}
        # Wynncraft's docs name it code_challenge_method, but its sign-in page asks for
        # code_challenge_type, so send both.
        query = urlencode({**self._params, "state": state, "code_challenge": challenge,
                           "code_challenge_method": "S256", "code_challenge_type": "S256"})
        return urlunsplit((self._base.scheme, self._base.netloc, self._base.path, query, ""))

    def _cleanup(self):
        cutoff = time.time() - config.OAUTH_LINK_MINUTES * 60
        for state in [s for s, p in self.pending.items() if p["created"] < cutoff]:
            del self.pending[state]

    def take(self, state: str):
        """Return and forget the sign-in attempt for this state (None if unknown or expired)."""
        self._cleanup()
        return self.pending.pop(state, None)

    def take_for_user(self, discord_id: int, state: str | None):
        """Code mode: find this user's attempt. If the pasted code carries a state, it must match."""
        self._cleanup()
        for s, p in list(self.pending.items()):
            if p["discord_id"] == discord_id and (state is None or state == s):
                return self.pending.pop(s)
        return None

    @staticmethod
    def split_pasted(text: str):
        """The callback page shows 'CODE~STATE'. Accept that, or a bare code, or a pasted URL."""
        text = text.strip()
        if "code=" in text:
            q = dict(parse_qsl(urlsplit(text).query or text.split("?", 1)[-1]))
            return q.get("code", ""), q.get("state")
        if "~" in text:
            code, state = text.rsplit("~", 1)
            return code.strip(), state.strip()
        return text, None

    # --- finishing a sign-in ---
    async def identify(self, code: str, attempt: dict) -> list[dict]:
        """Exchange the code and return the user's Minecraft profiles: [{uuid, username, primary}]."""
        form = {"grant_type": "authorization_code", "code": code, "redirect_uri": self.redirect_uri,
                "client_id": self.client_id, "code_verifier": attempt["verifier"]}
        if self.secret:
            form["client_secret"] = self.secret
        timeout = aiohttp.ClientTimeout(total=20)
        headers = {"User-Agent": "EmeraldLedgerBot/1.0"}
        async with aiohttp.ClientSession(timeout=timeout, headers=headers) as s:
            async with s.post(TOKEN_URL, data=form) as r:
                body = await r.json(content_type=None) if r.content_length != 0 else {}
                if r.status != 200 or not isinstance(body, dict) or "access_token" not in body:
                    raise OAuthError("Wynncraft didn't accept the sign-in code. It may have expired "
                                     "(codes last 5 minutes) or already been used. Please start again.")
                token = body["access_token"]
            async with s.get(ME_URL, headers={"Authorization": f"Bearer {token}"}) as r:
                if r.status != 200:
                    raise OAuthError(f"Couldn't read your Wynncraft account (HTTP {r.status}).")
                me = await r.json(content_type=None)
        profiles = []
        for uuid, prof in ((me or {}).get("profiles") or {}).items():
            if isinstance(prof, dict):
                profiles.append({"uuid": uuid, "username": prof.get("username") or uuid,
                                 "primary": bool(prof.get("primary"))})
        profiles.sort(key=lambda p: not p["primary"])  # primary first
        return profiles
