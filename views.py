"""Buttons and menus. PanelView is persistent: its buttons keep working after the bot restarts."""
import asyncio
import time

import discord

import actions
import charts
import config
import embeds
from oauth import OAuthError

EPHEMERAL_TIMEOUT = 600  # menus opened from a button stop responding after 10 minutes


def _db(i: discord.Interaction):
    return i.client.db


def _engine(i: discord.Interaction):
    return i.client.engine


# ---------- main panel ----------
class PanelView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Leaderboard", emoji="🏆", style=discord.ButtonStyle.primary, custom_id="panel:leaderboard", row=0)
    async def leaderboard(self, i: discord.Interaction, _):
        await i.response.send_message(embed=embeds.leaderboard(_db(i), _engine(i)), ephemeral=True)

    @discord.ui.button(label="Players", emoji="👤", style=discord.ButtonStyle.secondary, custom_id="panel:players", row=0)
    async def players(self, i: discord.Interaction, _):
        await i.response.send_message(embeds=[embeds.players_board(_db(i)), embeds.today(_db(i), _engine(i))],
                                      ephemeral=True)

    @discord.ui.button(label="Teams", emoji="👥", style=discord.ButtonStyle.secondary, custom_id="panel:teams", row=0)
    async def teams(self, i: discord.Interaction, _):
        await open_team_browser(i)

    @discord.ui.button(label="My stats", emoji="🙋", style=discord.ButtonStyle.secondary, custom_id="panel:me", row=0)
    async def me(self, i: discord.Interaction, _):
        p = _db(i).player_by_discord(i.user.id)
        if not p:
            return await i.response.send_message("You're not on a team yet. Press **Join a team** to sign up.", ephemeral=True)
        await i.response.send_message(embed=embeds.player(_db(i), p), ephemeral=True)

    @discord.ui.button(label="Achievements", emoji="🏅", style=discord.ButtonStyle.secondary, custom_id="panel:achievements", row=0)
    async def achievements(self, i: discord.Interaction, _):
        p = _db(i).player_by_discord(i.user.id)
        e = embeds.achievements_player(_db(i), p) if p else embeds.achievements_all(_db(i))
        await i.response.send_message(embed=e, ephemeral=True)

    @discord.ui.button(label="Bounties", emoji="🎯", style=discord.ButtonStyle.secondary, custom_id="panel:bounties", row=1)
    async def bounties(self, i: discord.Interaction, _):
        await i.response.send_message(embed=embeds.bounties(_db(i)), ephemeral=True)

    @discord.ui.button(label="Predict", emoji="🔮", style=discord.ButtonStyle.secondary, custom_id="panel:predict", row=1)
    async def predict(self, i: discord.Interaction, _):
        await open_prediction_menu(i)

    @discord.ui.button(label="Charts", emoji="📈", style=discord.ButtonStyle.secondary, custom_id="panel:charts", row=1)
    async def charts(self, i: discord.Interaction, _):
        await i.response.send_message("Pick a chart:", view=ChartView(_db(i)), ephemeral=True)

    @discord.ui.button(label="Alerts", emoji="🔔", style=discord.ButtonStyle.secondary, custom_id="panel:alerts", row=1)
    async def alerts(self, i: discord.Interaction, _):
        await i.response.send_message(toggle_alerts(i), ephemeral=True)

    @discord.ui.button(label="Join a team", emoji="➕", style=discord.ButtonStyle.success, custom_id="panel:join", row=1)
    async def join(self, i: discord.Interaction, _):
        await open_join_menu(i)


def toggle_alerts(i: discord.Interaction) -> str:
    db = _db(i)
    if not db.player_by_discord(i.user.id):
        return "Overtake alerts are for players on a team. Join a team first."
    on = db.toggle_alerts(i.user.id)
    if on:
        return ("🔔 Alerts **on**. I'll DM you when someone passes you in the round race "
                f"(at most once every {config.ALERT_COOLDOWN_MINUTES:g} minutes). Make sure DMs from server members are allowed.")
    return "🔕 Alerts **off**."


# ---------- team browser ----------
class TeamBrowser(discord.ui.View):
    def __init__(self, db, index=0):
        super().__init__(timeout=EPHEMERAL_TIMEOUT)
        self.db = db
        self.teams = db.teams()
        self.index = index % max(1, len(self.teams))
        select = discord.ui.Select(placeholder="Jump to a team…", row=0, options=[
            discord.SelectOption(label=t["name"][:100], value=str(k), description=f"{t['points']} pts · {t['size']} players",
                                 default=(k == self.index))
            for k, t in enumerate(self.teams[:25])])
        select.callback = self._picked
        self.add_item(select)

    def embed(self):
        return embeds.team(self.db, self.db.team(self.teams[self.index]["id"]))

    async def _show(self, i, index):
        view = TeamBrowser(self.db, index)
        await i.response.edit_message(embed=view.embed(), view=view)

    async def _picked(self, i: discord.Interaction):
        await self._show(i, int(i.data["values"][0]))

    @discord.ui.button(label="Previous", emoji="◀️", row=1)
    async def prev(self, i: discord.Interaction, _):
        await self._show(i, self.index - 1)

    @discord.ui.button(label="Next", emoji="▶️", row=1)
    async def next(self, i: discord.Interaction, _):
        await self._show(i, self.index + 1)


async def open_team_browser(i: discord.Interaction, team_id=None):
    db = _db(i)
    teams = db.teams()
    if not teams:
        return await i.response.send_message("No teams yet.", ephemeral=True)
    index = next((k for k, t in enumerate(teams) if t["id"] == team_id), 0)
    view = TeamBrowser(db, index)
    await i.response.send_message(embed=view.embed(), view=view, ephemeral=True)


# ---------- predictions ----------
def predictions_open(rnd):
    return rnd is not None and time.time() < embeds.prediction_lock_time(rnd)


async def make_prediction(i: discord.Interaction, uuid: str, edit=False):
    db, engine = _db(i), _engine(i)
    rnd = db.current_round()
    if not engine.active or not rnd:
        msg = "The competition isn't running."
    elif not predictions_open(rnd):
        msg = "Predictions for today are closed. Try again tomorrow, right after midnight."
    else:
        p = db.player(uuid)
        if not p:
            msg = "That player isn't in the competition."
        else:
            db.set_prediction(rnd["id"], i.user.id, uuid)
            team = db.team(p["team_id"])
            msg = (f"🔮 You picked **{p['username']}** ({team['name']}) to be today's top earner. "
                   f"You can change your pick until <t:{embeds.prediction_lock_time(rnd)}:R>.")
    if edit:
        await i.response.edit_message(content=msg, embed=None, view=None)
    else:
        await i.response.send_message(msg, ephemeral=True)


class PredictView(discord.ui.View):
    """Pick a player; with more than 25 players, pick their team first."""

    def __init__(self, db, team_id=None):
        super().__init__(timeout=EPHEMERAL_TIMEOUT)
        players = db.players() if team_id is None else db.players(team_id)
        if team_id is None and len(players) > 25:
            sel = discord.ui.Select(placeholder="Pick a team…", options=[
                discord.SelectOption(label=t["name"][:100], value=str(t["id"])) for t in db.teams()[:25]])

            async def team_cb(i: discord.Interaction):
                await i.response.edit_message(view=PredictView(db, int(i.data["values"][0])))
            sel.callback = team_cb
        else:
            teams = {t["id"]: t["name"] for t in db.teams()}
            sel = discord.ui.Select(placeholder="Who will earn the most XP today?", options=[
                discord.SelectOption(label=p["username"], value=p["uuid"], description=teams.get(p["team_id"], ""))
                for p in players[:25]])

            async def player_cb(i: discord.Interaction):
                await make_prediction(i, i.data["values"][0], edit=True)
            sel.callback = player_cb
        self.add_item(sel)


async def open_prediction_menu(i: discord.Interaction):
    db, engine = _db(i), _engine(i)
    rnd = db.current_round()
    if not engine.active or not rnd:
        return await i.response.send_message("The competition isn't running.", ephemeral=True)
    if not predictions_open(rnd):
        return await i.response.send_message(embed=embeds.predictions(db, i.user.id), ephemeral=True)
    if not db.players():
        return await i.response.send_message("No players yet.", ephemeral=True)
    await i.response.send_message(embed=embeds.predictions(db, i.user.id), view=PredictView(db), ephemeral=True)


# ---------- joining ----------
class JoinModal(discord.ui.Modal, title="Join a team"):
    minecraft_name = discord.ui.TextInput(label="Your Minecraft username", min_length=3, max_length=36,
                                          placeholder="Exactly as it appears in game")

    def __init__(self, team_id: int, team_name: str):
        super().__init__(title=f"Join {team_name}"[:45])
        self.team_id = team_id

    async def on_submit(self, i: discord.Interaction):
        await i.response.defer(ephemeral=True, thinking=True)
        db = _db(i)
        team = db.team(self.team_id)
        if not team:
            return await i.followup.send("That team no longer exists.", ephemeral=True)
        msg = await actions.add_player(i.client, i.guild, team, str(self.minecraft_name), i.user, self_join=True)
        await i.followup.send(msg, ephemeral=True)
        if msg.startswith("✅"):
            await _engine(i).announce(discord.Embed(
                description=f"➕ {i.user.mention} joined **{team['name']}** as **{self.minecraft_name}**",
                color=team["color"]))


def join_blocker(i: discord.Interaction) -> str | None:
    db = _db(i)
    if db.get("joining", "1") != "1":
        return "🔒 Joining is closed right now. Ask an admin if you need to be added."
    existing = db.player_by_discord(i.user.id)
    if existing:
        return (f"You're already on **{db.team(existing['team_id'])['name']}**. "
                "Players can only be on one team; ask an admin if you need to switch.")
    if i.guild is None:
        return "Join from inside the server."
    return None


class JoinView(discord.ui.View):
    def __init__(self, db):
        super().__init__(timeout=EPHEMERAL_TIMEOUT)
        open_teams = [t for t in db.teams() if t["size"] < config.MAX_TEAM_SIZE][:25]
        sel = discord.ui.Select(placeholder="Pick your team…", options=[
            discord.SelectOption(label=t["name"][:100], value=str(t["id"]),
                                 description=f"{t['size']}/{config.MAX_TEAM_SIZE} players · {t['points']} pts")
            for t in open_teams])
        sel.callback = self._picked
        self.add_item(sel)

    async def _picked(self, i: discord.Interaction):
        blocked = join_blocker(i)
        if blocked:
            return await i.response.edit_message(content=blocked, view=None)
        team = _db(i).team(int(i.data["values"][0]))
        if actions.verification_required(i.client):
            return await start_sign_in(i, "join", team, edit=True)
        await i.response.send_modal(JoinModal(team["id"], team["name"]))


async def open_join_menu(i: discord.Interaction):
    blocked = join_blocker(i)
    if blocked:
        return await i.response.send_message(blocked, ephemeral=True)
    db = _db(i)
    if not any(t["size"] < config.MAX_TEAM_SIZE for t in db.teams()):
        return await i.response.send_message("Every team is full (or there are no teams yet).", ephemeral=True)
    note = " You'll sign in with Wynncraft next to prove your account." if actions.verification_required(i.client) else ""
    await i.response.send_message("Which team do you want to join? **You can only join one**, so choose carefully." + note,
                                  view=JoinView(db), ephemeral=True)


# ---------- charts ----------
async def send_chart(i: discord.Interaction, kind: str, team_id=None):
    await i.response.defer(ephemeral=True, thinking=True)
    draw = charts.prepare(_db(i), kind, team_id)
    buf = await asyncio.to_thread(draw)
    await i.followup.send(file=discord.File(buf, filename=f"{kind}.png"), ephemeral=True)


class ChartView(discord.ui.View):
    def __init__(self, db):
        super().__init__(timeout=EPHEMERAL_TIMEOUT)
        options = [discord.SelectOption(label=label, value=kind)
                   for kind, label in charts.CHART_KINDS.items() if kind != "players"]
        options += [discord.SelectOption(label=f"Players: {t['name']}"[:100], value=f"players:{t['id']}")
                    for t in db.teams()[:22]]
        sel = discord.ui.Select(placeholder="Pick a chart…", options=options)
        sel.callback = self._picked
        self.add_item(sel)

    async def _picked(self, i: discord.Interaction):
        value = i.data["values"][0]
        kind, _, tid = value.partition(":")
        await send_chart(i, kind, int(tid) if tid else None)


# ---------- Wynncraft sign-in ----------
def sign_in_embed(bot, purpose, team=None):
    what = f"join **{team['name']}**" if purpose == "join" and team else "verify your account"
    steps = ["1. Press **Sign in with Wynncraft** and log in on wynncraft.com.",
             "2. Approve Emerald Ledger. It only asks for your account identity, nothing else."]
    if bot.oauth.automatic:
        steps.append("3. That's it: you'll be linked automatically and get a message here.")
    else:
        steps += ["3. You'll land on a page with a code. Press **Copy**.",
                  "4. Come back here, press **Enter code**, and paste it."]
    return discord.Embed(
        title="🔐 Sign in with Wynncraft",
        description=(f"To {what}, prove which Minecraft account is yours.\n\n" + "\n".join(steps)
                     + f"\n\n-# The link works once and expires in {config.OAUTH_LINK_MINUTES} minutes. "
                       "Your Minecraft account is the primary one on your Wynncraft account."),
        color=0x57F287)


class SignInView(discord.ui.View):
    def __init__(self, url: str, code_mode: bool):
        super().__init__(timeout=config.OAUTH_LINK_MINUTES * 60)
        self.remove_item(self.enter_code)  # re-added after the link so the sign-in button comes first
        self.add_item(discord.ui.Button(label="Sign in with Wynncraft", emoji="🔐", url=url))
        if code_mode:
            self.add_item(self.enter_code)

    @discord.ui.button(label="Enter code", emoji="📋", style=discord.ButtonStyle.primary)
    async def enter_code(self, i: discord.Interaction, _):
        await i.response.send_modal(CodeModal())


class CodeModal(discord.ui.Modal, title="Paste your sign-in code"):
    code = discord.ui.TextInput(label="Code from the sign-in page", style=discord.TextStyle.paragraph,
                                placeholder="Paste the whole code here", max_length=1000)

    async def on_submit(self, i: discord.Interaction):
        await i.response.defer(ephemeral=True, thinking=True)
        bot = i.client
        code, state = bot.oauth.split_pasted(str(self.code))
        attempt = bot.oauth.take_for_user(i.user.id, state)
        if not attempt or not code:
            return await i.followup.send("That code doesn't match a sign-in you started, or it expired. "
                                         "Press the join or verify button again to get a fresh link.", ephemeral=True)
        try:
            profiles = await bot.oauth.identify(code, attempt)
            ok, msg = await actions.complete_sign_in(bot, attempt, profiles)
        except OAuthError as e:
            msg = f"⚠️ {e}"
        await i.followup.send(msg, ephemeral=True)


async def start_sign_in(i: discord.Interaction, purpose: str, team=None, edit=False):
    bot = i.client
    url = bot.oauth.start(i.user.id, i.guild.id if i.guild else None, purpose,
                          team["id"] if team else None, interaction=None if not bot.oauth.automatic else i)
    embed, view = sign_in_embed(bot, purpose, team), SignInView(url, code_mode=not bot.oauth.automatic)
    if edit:
        await i.response.edit_message(content=None, embed=embed, view=view)
    else:
        await i.response.send_message(embed=embed, view=view, ephemeral=True)
