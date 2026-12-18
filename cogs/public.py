"""Commands anyone in the server can use."""
import asyncio

import discord
from discord import app_commands
from discord.ext import commands

import charts
import embeds
import views
import config
from actions import add_player, verification_required


async def team_autocomplete(interaction: discord.Interaction, current: str):
    return [app_commands.Choice(name=t["name"], value=t["name"])
            for t in interaction.client.db.teams() if current.lower() in t["name"].lower()][:25]


async def player_autocomplete(interaction: discord.Interaction, current: str):
    return [app_commands.Choice(name=p["username"], value=p["username"])
            for p in interaction.client.db.players() if current.lower() in p["username"].lower()][:25]


class Public(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.db = bot.db
        self.engine = bot.engine

    @app_commands.command(name="menu", description="Open the competition menu (buttons for everything)")
    async def menu(self, interaction: discord.Interaction):
        await interaction.response.send_message(embed=embeds.scoreboard(self.db, self.engine),
                                                view=views.PanelView(), ephemeral=True)

    @app_commands.command(name="leaderboard", description="Team standings: projected points and XP")
    async def leaderboard(self, interaction: discord.Interaction):
        await interaction.response.send_message(embed=embeds.leaderboard(self.db, self.engine))

    @app_commands.command(name="today", description="Today's top earners (daily highlight race)")
    async def today(self, interaction: discord.Interaction):
        await interaction.response.send_message(embed=embeds.today(self.db, self.engine))

    @app_commands.command(name="players", description="Every player ranked by XP gained, with the points their place is worth")
    async def players(self, interaction: discord.Interaction):
        await interaction.response.send_message(embed=embeds.players_board(self.db))

    @app_commands.command(name="teams", description="List every team and its players")
    async def teams(self, interaction: discord.Interaction):
        await interaction.response.send_message(embed=embeds.teams_overview(self.db))

    @app_commands.command(name="team", description="Browse teams (yours or a rival's) with buttons")
    @app_commands.describe(team="Team to open first (optional)")
    @app_commands.autocomplete(team=team_autocomplete)
    async def team(self, interaction: discord.Interaction, team: str | None = None):
        t = self.db.team_by_name(team) if team else None
        if team and not t:
            return await interaction.response.send_message(f"No team called **{team}**.", ephemeral=True)
        if not t:
            me = self.db.player_by_discord(interaction.user.id)
            t = self.db.team(me["team_id"]) if me else None
        await views.open_team_browser(interaction, t["id"] if t else None)

    @app_commands.command(name="player", description="Stats for one competitor")
    @app_commands.describe(name="Minecraft username (leave empty for yourself)")
    @app_commands.autocomplete(name=player_autocomplete)
    async def player(self, interaction: discord.Interaction, name: str | None = None):
        p = self.db.player_by_name(name) if name else self.db.player_by_discord(interaction.user.id)
        if not p:
            msg = f"**{name}** isn't in the competition." if name else "You're not on a team yet. Use `/join`."
            return await interaction.response.send_message(msg, ephemeral=True)
        await interaction.response.send_message(embed=embeds.player(self.db, p))

    @app_commands.command(name="compare", description="Put two teams head to head")
    @app_commands.autocomplete(team_a=team_autocomplete, team_b=team_autocomplete)
    async def compare(self, interaction: discord.Interaction, team_a: str, team_b: str):
        a, b = self.db.team_by_name(team_a), self.db.team_by_name(team_b)
        if not a or not b:
            return await interaction.response.send_message("One of those teams doesn't exist.", ephemeral=True)
        await interaction.response.send_message(embed=embeds.compare(self.db, a, b))

    @app_commands.command(name="achievements", description="All achievements and who has unlocked them")
    @app_commands.describe(player="Show one player's achievements instead")
    @app_commands.autocomplete(player=player_autocomplete)
    async def achievements(self, interaction: discord.Interaction, player: str | None = None):
        if player:
            p = self.db.player_by_name(player)
            if not p:
                return await interaction.response.send_message(f"**{player}** isn't in the competition.", ephemeral=True)
            return await interaction.response.send_message(embed=embeds.achievements_player(self.db, p))
        await interaction.response.send_message(embed=embeds.achievements_all(self.db))

    @app_commands.command(name="history", description="Past days' top earners")
    async def history(self, interaction: discord.Interaction):
        await interaction.response.send_message(embed=embeds.history(self.db))

    @app_commands.command(name="rules", description="How the competition works")
    async def rules(self, interaction: discord.Interaction):
        await interaction.response.send_message(embed=embeds.rules(self.db, self.engine))

    @app_commands.command(name="join", description="Join a team (you can only join one)")
    @app_commands.describe(team="Team to join", minecraft_name="Your Minecraft username (not needed when sign-in is on)")
    @app_commands.autocomplete(team=team_autocomplete)
    async def join(self, interaction: discord.Interaction, team: str | None = None, minecraft_name: str | None = None):
        verify = verification_required(self.bot)
        if not team or (not minecraft_name and not verify):
            return await views.open_join_menu(interaction)
        blocked = views.join_blocker(interaction)
        if blocked:
            return await interaction.response.send_message(blocked, ephemeral=True)
        t = self.db.team_by_name(team)
        if not t:
            return await interaction.response.send_message(f"No team called **{team}**.", ephemeral=True)
        if t["size"] >= config.MAX_TEAM_SIZE:
            return await interaction.response.send_message(f"**{t['name']}** is full.", ephemeral=True)
        if verify:  # your account comes from the Wynncraft sign-in, not a typed name
            return await views.start_sign_in(interaction, "join", t)
        await interaction.response.defer(ephemeral=True, thinking=True)
        msg = await add_player(self.bot, interaction.guild, t, minecraft_name, interaction.user, self_join=True)
        await interaction.followup.send(msg, ephemeral=True)
        if msg.startswith("✅"):
            await self.engine.announce(discord.Embed(
                description=f"➕ {interaction.user.mention} joined **{t['name']}** as **{minecraft_name}**",
                color=t["color"]))

    @app_commands.command(name="verify", description="Prove your Minecraft account is yours by signing in with Wynncraft")
    async def verify(self, interaction: discord.Interaction):
        if not self.bot.oauth.enabled:
            return await interaction.response.send_message("Wynncraft sign-in isn't set up on this server.", ephemeral=True)
        me = self.db.player_by_discord(interaction.user.id)
        if me and me["verified"]:
            return await interaction.response.send_message(f"🔐 You're already verified as **{me['username']}**.", ephemeral=True)
        await views.start_sign_in(interaction, "verify")

    @app_commands.command(name="predict", description="Predict today's top XP earner")
    @app_commands.describe(player="Your pick (leave empty to choose from a menu)")
    @app_commands.autocomplete(player=player_autocomplete)
    async def predict(self, interaction: discord.Interaction, player: str | None = None):
        if not player:
            return await views.open_prediction_menu(interaction)
        p = self.db.player_by_name(player)
        if not p:
            return await interaction.response.send_message(f"**{player}** isn't in the competition.", ephemeral=True)
        await views.make_prediction(interaction, p["uuid"])

    @app_commands.command(name="predictions", description="Today's picks and the best predictors")
    async def predictions(self, interaction: discord.Interaction):
        await interaction.response.send_message(embed=embeds.predictions(self.db, interaction.user.id))

    @app_commands.command(name="alerts", description="Turn DMs on or off for when someone overtakes you")
    async def alerts(self, interaction: discord.Interaction):
        await interaction.response.send_message(views.toggle_alerts(interaction), ephemeral=True)

    @app_commands.command(name="bounties", description="Open bounties and team challenges")
    async def bounties(self, interaction: discord.Interaction):
        await interaction.response.send_message(embed=embeds.bounties(self.db))

    @app_commands.command(name="chart", description="Progress charts")
    @app_commands.describe(kind="Which chart", team="For the players chart: which team")
    @app_commands.choices(kind=[app_commands.Choice(name=label, value=k) for k, label in charts.CHART_KINDS.items()])
    @app_commands.autocomplete(team=team_autocomplete)
    async def chart(self, interaction: discord.Interaction, kind: app_commands.Choice[str], team: str | None = None):
        t = self.db.team_by_name(team) if team else None
        if kind.value == "players" and not t:
            me = self.db.player_by_discord(interaction.user.id)
            t = self.db.team(me["team_id"]) if me else None
        await interaction.response.defer(thinking=True)
        buf = await asyncio.to_thread(charts.prepare(self.db, kind.value, t["id"] if t else None))
        await interaction.followup.send(file=discord.File(buf, filename=f"{kind.value}.png"))


async def setup(bot):
    await bot.add_cog(Public(bot))
