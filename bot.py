"""Wynncraft team XP competition bot. Run with: python bot.py"""
import asyncio
import logging

import discord
from discord.ext import commands

import config
from db import DB
from engine import Engine
from oauth import WynnOAuth
from views import PanelView
from wynn import WynnAPI

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("bot")


class CompetitionBot(commands.Bot):
    def __init__(self):
        # Slash commands only, so no privileged intents are needed.
        super().__init__(command_prefix=commands.when_mentioned, intents=discord.Intents.default())
        self.db = DB(config.DATABASE_PATH)
        self.api = WynnAPI(config.WYNN_API_TOKEN)
        self.engine = Engine(self, self.db, self.api)
        self.oauth = WynnOAuth()
        self._loop_task = None
        self._web = None

    async def setup_hook(self):
        self.add_view(PanelView())  # keeps scoreboard buttons working after restarts
        await self.load_extension("cogs.public")
        await self.load_extension("cogs.admin")
        if config.GUILD_ID:
            guild = discord.Object(id=config.GUILD_ID)
            self.tree.copy_global_to(guild=guild)
            synced = await self.tree.sync(guild=guild)
            log.info("Synced %d commands to server %s", len(synced), config.GUILD_ID)
        else:
            synced = await self.tree.sync()
            log.info("Synced %d global commands (can take up to an hour to appear)", len(synced))
        self._loop_task = asyncio.create_task(self.engine.run_forever())
        if self.oauth.automatic:
            import web
            self._web = await web.start(self)
        elif self.oauth.enabled:
            log.info("Wynncraft sign-in on (code mode): players paste a code from %s", self.oauth.redirect_uri)

    async def on_ready(self):
        log.info("Logged in as %s", self.user)
        await self.update_presence()

    async def update_presence(self):
        from embeds import comp_name
        await self.change_presence(activity=discord.Game(f"{comp_name(self.db)} · /menu"))

    async def close(self):
        if self._loop_task:
            self._loop_task.cancel()
        await self.api.close()
        if self._web:
            await self._web.cleanup()
        await super().close()


if __name__ == "__main__":
    if not config.DISCORD_TOKEN:
        raise SystemExit("Set DISCORD_TOKEN in your .env file (see .env.example).")
    CompetitionBot().run(config.DISCORD_TOKEN, log_handler=None)
