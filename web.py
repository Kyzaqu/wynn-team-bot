"""Automatic sign-in mode: a tiny web server that receives Wynncraft sign-ins.

Only used when OAUTH_WEB_PORT is set. Wynncraft sends players back to WYNN_OAUTH_REDIRECT_URI,
which must reach this server over https (a reverse proxy or tunnel in front of it; see README).
"""
import html
import logging
from urllib.parse import urlsplit

from aiohttp import web

import actions
import config
from oauth import OAuthError

log = logging.getLogger("web")

PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Emerald Ledger · {title}</title>
<style>
  body{{margin:0;min-height:100vh;display:grid;place-items:center;background:#1e1f22;color:#f2f3f5;
       font:16px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif}}
  main{{max-width:440px;margin:24px;padding:32px;background:#2b2d31;border-radius:14px;text-align:center}}
  .icon{{font-size:44px}} h1{{font-size:22px;margin:8px 0 12px}} p{{color:#b5bac1;margin:0}}
</style></head>
<body><main><div class="icon">{icon}</div><h1>{title}</h1><p>{message}</p></main></body></html>"""


def _plain(markdown: str) -> str:
    """Discord markdown -> safe HTML text for the page."""
    text = html.escape(markdown.replace("**", "").replace("-# ", ""))
    return text.replace("\n", "<br>")


def page(ok: bool, title: str, message: str) -> web.Response:
    body = PAGE.format(icon="✅" if ok else "⚠️", title=html.escape(title), message=_plain(message))
    return web.Response(text=body, content_type="text/html", status=200 if ok else 400)


def make_app(bot) -> web.Application:
    path = urlsplit(bot.oauth.redirect_uri).path or "/"

    async def callback(request: web.Request):
        q = request.query
        attempt = bot.oauth.take(q.get("state", "")) if q.get("state") else None
        if q.get("error"):
            if attempt:
                await actions.tell_player(bot, attempt, "Sign-in was cancelled. Press the button again to retry.")
            return page(False, "Sign-in cancelled", q.get("error_description") or q["error"])
        if not attempt or not q.get("code"):
            return page(False, "Link expired",
                        "This sign-in link is unknown or expired. Go back to Discord and press the button again.")
        try:
            profiles = await bot.oauth.identify(q["code"], attempt)
            ok, msg = await actions.complete_sign_in(bot, attempt, profiles)
        except OAuthError as e:
            ok, msg = False, str(e)
        except Exception:
            log.exception("Sign-in failed")
            ok, msg = False, "Something went wrong on our side. Please try again in a minute."
        await actions.tell_player(bot, attempt, msg)
        return page(ok, "You're all set!" if ok else "Couldn't finish sign-in",
                    msg + ("\n\nYou can close this tab and go back to Discord." if ok else ""))

    async def health(_):
        return web.Response(text="Emerald Ledger is running.")

    app = web.Application()
    app.router.add_get(path, callback)
    if path != "/":
        app.router.add_get("/", health)
    return app


async def start(bot):
    runner = web.AppRunner(make_app(bot))
    await runner.setup()
    site = web.TCPSite(runner, config.OAUTH_WEB_HOST, config.OAUTH_WEB_PORT)
    await site.start()
    log.info("Sign-in server listening on %s:%s (Wynncraft redirects to %s)",
             config.OAUTH_WEB_HOST, config.OAUTH_WEB_PORT, bot.oauth.redirect_uri)
    return runner
