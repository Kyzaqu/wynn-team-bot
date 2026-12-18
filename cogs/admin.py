"""Admin commands. Only members with the Manage Server permission see these."""
import asyncio
import time

import discord
from discord import app_commands
from discord.ext import commands

import actions
import config
import embeds
import scoring
from cogs.public import player_autocomplete, team_autocomplete
from utils import parse_color
from views import PanelView
from wynn import WynnError


async def bounty_autocomplete(interaction: discord.Interaction, current: str):
    return [app_commands.Choice(name=f"#{b['id']} {b['title']}"[:100], value=b["id"])
            for b in interaction.client.db.active_bounties() if current.lower() in b["title"].lower()][:25]


async def challenge_autocomplete(interaction: discord.Interaction, current: str):
    db = interaction.client.db
    out = []
    for c in db.active_challenges():
        a, b = db.team(c["team_a"]), db.team(c["team_b"])
        name = f"#{c['id']} {a['name'] if a else '?'} vs {b['name'] if b else '?'}"
        if current.lower() in name.lower():
            out.append(app_commands.Choice(name=name[:100], value=c["id"]))
    return out[:25]


BOUNTY_KINDS = [
    app_commands.Choice(name="First to gain an XP goal", value="first_to"),
    app_commands.Choice(name="Most XP before a deadline", value="most_xp"),
    app_commands.Choice(name="Manual (I pick the winner)", value="manual"),
]


class Admin(commands.Cog):
    admin = app_commands.Group(name="admin", description="Run the competition",
                               default_permissions=discord.Permissions(manage_guild=True), guild_only=True)

    def __init__(self, bot):
        self.bot = bot
        self.db = bot.db
        self.engine = bot.engine

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        perms = getattr(interaction.user, "guild_permissions", None)
        if perms and perms.manage_guild:
            return True
        await interaction.response.send_message("You need the Manage Server permission for this.", ephemeral=True)
        return False

    # ---------- teams ----------
    @admin.command(name="team-create", description="Create a team and its Discord role")
    @app_commands.describe(name="Team name", color="Hex color, like #ff8800 (also used for the role)",
                           channels="Make a private text and voice channel for the team (default: yes)")
    async def team_create(self, interaction: discord.Interaction, name: str, color: str | None = None,
                          channels: bool = True):
        name = name.strip()[:50]
        if self.db.team_by_name(name):
            return await interaction.response.send_message("That team already exists.", ephemeral=True)
        await interaction.response.defer()
        self.db.create_team(name, parse_color(color))
        team = self.db.team_by_name(name)
        role, warn = await actions.ensure_team_role(interaction.guild, self.db, team)
        msg = f"✅ Created team **{name}**" + (f" with role {role.mention}" if role else "")
        if channels and role:
            made, cwarn = await actions.create_team_channels(interaction.guild, self.db, team)
            if made:
                msg += " and private channels " + " ".join(c.mention for c in made)
            if cwarn:
                warn = (warn + "\n⚠️ " if warn else "") + cwarn
        msg += "."
        if warn:
            msg += f"\n⚠️ {warn}"
        await interaction.followup.send(msg, allowed_mentions=discord.AllowedMentions.none())
        await self.engine.update_scoreboard()

    @admin.command(name="team-role", description="Use an existing role for a team, or recreate its role")
    @app_commands.describe(role="Existing role to use (leave empty to create one)")
    @app_commands.autocomplete(team=team_autocomplete)
    async def team_role(self, interaction: discord.Interaction, team: str, role: discord.Role | None = None):
        t = self.db.team_by_name(team)
        if not t:
            return await interaction.response.send_message("No such team.", ephemeral=True)
        await interaction.response.defer()
        if role:
            self.db.set_team_role(t["id"], role.id)
        else:
            self.db.set_team_role(t["id"], None)
            role, warn = await actions.ensure_team_role(interaction.guild, self.db, self.db.team(t["id"]))
            if warn:
                return await interaction.followup.send(f"⚠️ {warn}")
        # give it to everyone already on the team
        problems = []
        for p in self.db.players(t["id"]):
            if p["discord_id"]:
                try:
                    member = interaction.guild.get_member(p["discord_id"]) or await interaction.guild.fetch_member(p["discord_id"])
                    await member.add_roles(role, reason="Competition team role")
                except discord.HTTPException:
                    problems.append(p["username"])
        await actions.sync_team_channel_permissions(interaction.guild, self.db, t)
        msg = f"✅ **{t['name']}** now uses {role.mention}."
        if problems:
            msg += f"\n⚠️ Couldn't give it to: {', '.join(problems)}. {actions.ROLE_HELP}"
        await interaction.followup.send(msg, allowed_mentions=discord.AllowedMentions.none())

    @admin.command(name="team-channels", description="Create a team's missing channels, or link ones you already made")
    @app_commands.describe(text="Existing text channel to use", voice="Existing voice channel to use",
                           make_private="Lock linked channels to the team role (default: yes)")
    @app_commands.autocomplete(team=team_autocomplete)
    async def team_channels_cmd(self, interaction: discord.Interaction, team: str,
                                text: discord.TextChannel | None = None, voice: discord.VoiceChannel | None = None,
                                make_private: bool = True):
        t = self.db.team_by_name(team)
        if not t:
            return await interaction.response.send_message("No such team.", ephemeral=True)
        await interaction.response.defer()
        if text or voice:
            warn = await actions.link_team_channels(interaction.guild, self.db, t, text, voice, make_private)
            linked = " ".join(c.mention for c in (text, voice) if c)
            msg = f"🔗 **{t['name']}** now uses {linked}" + (" (private to the team)." if make_private and not warn else ".")
        else:
            made, warn = await actions.create_team_channels(interaction.guild, self.db, t)
            msg = (f"✅ Made {' '.join(c.mention for c in made)} for **{t['name']}**." if made
                   else f"**{t['name']}** already has both channels.")
        if warn:
            msg += f"\n⚠️ {warn}"
        await interaction.followup.send(msg, allowed_mentions=discord.AllowedMentions.none())

    @admin.command(name="team-delete", description="Delete a team, its role and channels, and remove its players")
    @app_commands.autocomplete(team=team_autocomplete)
    async def team_delete(self, interaction: discord.Interaction, team: str):
        t = self.db.team_by_name(team)
        if not t:
            return await interaction.response.send_message("No such team.", ephemeral=True)
        await interaction.response.defer()
        role = interaction.guild.get_role(t["role_id"]) if t.get("role_id") else None
        note = ""
        cwarn = await actions.delete_team_channels(interaction.guild, self.db, t)
        if cwarn:
            note += f"\n⚠️ {cwarn}"
        self.db.delete_team(t["id"])
        if role:
            try:
                await role.delete(reason="Competition team deleted")
            except discord.HTTPException:
                note += "\n⚠️ I couldn't delete the team's role; remove it by hand."
        await interaction.followup.send(f"🗑️ Deleted team **{t['name']}**.{note}")
        await self.engine.update_scoreboard()

    # ---------- players ----------
    @admin.command(name="player-add", description="Add a Wynncraft player to a team")
    @app_commands.describe(team="Team", minecraft_name="Minecraft username or UUID",
                           discord_user="Their Discord account (gives them the team role)")
    @app_commands.autocomplete(team=team_autocomplete)
    async def player_add(self, interaction: discord.Interaction, team: str, minecraft_name: str,
                         discord_user: discord.Member | None = None):
        t = self.db.team_by_name(team)
        if not t:
            return await interaction.response.send_message("No such team.", ephemeral=True)
        await interaction.response.defer()
        msg = await actions.add_player(self.bot, interaction.guild, t, minecraft_name, discord_user, self_join=False)
        await interaction.followup.send(msg, allowed_mentions=discord.AllowedMentions.none())

    @admin.command(name="player-remove", description="Remove a player from the competition")
    @app_commands.autocomplete(player=player_autocomplete)
    async def player_remove(self, interaction: discord.Interaction, player: str):
        p = self.db.player_by_name(player)
        if not p:
            return await interaction.response.send_message("No such player.", ephemeral=True)
        await interaction.response.defer()
        await actions.remove_team_role(interaction.guild, self.db, p["discord_id"], self.db.team(p["team_id"]))
        self.db.remove_player(p["uuid"])
        await interaction.followup.send(f"🗑️ Removed **{p['username']}**.")
        await self.engine.update_scoreboard()

    @admin.command(name="player-move", description="Move a player to another team (points already won stay put)")
    @app_commands.autocomplete(player=player_autocomplete, team=team_autocomplete)
    async def player_move(self, interaction: discord.Interaction, player: str, team: str):
        p, t = self.db.player_by_name(player), self.db.team_by_name(team)
        if not p or not t:
            return await interaction.response.send_message("Player or team not found.", ephemeral=True)
        if p["team_id"] == t["id"]:
            return await interaction.response.send_message("They're already on that team.", ephemeral=True)
        if t["size"] >= config.MAX_TEAM_SIZE:
            return await interaction.response.send_message(f"**{t['name']}** is full.", ephemeral=True)
        await interaction.response.defer()
        old = self.db.team(p["team_id"])
        self.db.move_player(p["uuid"], t["id"])
        warn = None
        if p["discord_id"]:
            await actions.remove_team_role(interaction.guild, self.db, p["discord_id"], old)
            try:
                member = interaction.guild.get_member(p["discord_id"]) or await interaction.guild.fetch_member(p["discord_id"])
                warn = await actions.give_team_role(interaction.guild, self.db, member, t)
                await actions.welcome_to_team(interaction.guild, self.db, t, member, p["username"])
            except discord.HTTPException:
                warn = "They're no longer in the server, so no role was given."
        await interaction.followup.send(f"↔️ Moved **{p['username']}** from **{old['name']}** to **{t['name']}**."
                                        + (f"\n⚠️ {warn}" if warn else ""))
        await self.engine.update_scoreboard()

    @admin.command(name="joining", description="Open or close self-joining (/join and the Join button)")
    async def joining(self, interaction: discord.Interaction, open: bool):
        self.db.set("joining", 1 if open else 0)
        await interaction.response.send_message("🔓 Joining is **open**." if open else "🔒 Joining is **closed**.")

    @admin.command(name="verification", description="Require Wynncraft sign-in for self-joining")
    async def verification(self, interaction: discord.Interaction, required: bool):
        if required and not self.bot.oauth.enabled:
            return await interaction.response.send_message(
                "Wynncraft sign-in isn't set up yet. Add WYNN_OAUTH_URL to .env first (see the README).", ephemeral=True)
        self.db.set("require_verification", 1 if required else 0)
        unverified = [p["username"] for p in self.db.players() if not p["verified"]]
        msg = ("🔐 Players must now sign in with Wynncraft to join." if required
               else "🔓 Players can join by typing their Minecraft name (no sign-in).")
        if required and unverified:
            msg += (f"\n{len(unverified)} current player(s) aren't verified: {', '.join(unverified[:20])}. "
                    "They can verify with `/verify`.")
        await interaction.response.send_message(msg)

    @admin.command(name="name", description="Rename the competition (shown on the scoreboard and announcements)")
    @app_commands.describe(name="For example: The Ascension Cup, or The Ascension Cup II for a second season")
    async def name(self, interaction: discord.Interaction, name: app_commands.Range[str, 2, 60]):
        name = " ".join(name.split())
        self.db.set("competition_name", name)
        await interaction.response.send_message(f"🏷️ The competition is now called **{name}**.")
        await self.engine.update_scoreboard()
        try:
            await self.bot.update_presence()
        except Exception:
            pass

    # ---------- channels ----------
    @admin.command(name="channel", description="Set the channel for results, alerts and achievements")
    async def channel(self, interaction: discord.Interaction, channel: discord.TextChannel):
        self.db.set("channel", channel.id)
        await interaction.response.send_message(f"📣 Announcements will go to {channel.mention}.")

    @admin.command(name="scoreboard", description="Post the live scoreboard (with buttons) in a channel")
    async def scoreboard(self, interaction: discord.Interaction, channel: discord.TextChannel):
        await interaction.response.defer(ephemeral=True)
        try:
            msg = await channel.send(embed=embeds.scoreboard(self.db, self.engine), view=PanelView())
        except discord.Forbidden:
            return await interaction.followup.send(f"I can't post in {channel.mention}.", ephemeral=True)
        old_ch, old_msg = self.db.get("scoreboard_channel"), self.db.get("scoreboard_message")
        self.db.set("scoreboard_channel", channel.id)
        self.db.set("scoreboard_message", msg.id)
        self.engine._scoreboard_msg = msg
        try:
            await msg.pin(reason="Live competition scoreboard")
        except discord.HTTPException:
            pass
        note = ""
        if old_ch and old_msg and int(old_msg) != msg.id:
            note = " The old scoreboard message will no longer update; you can delete it."
        await interaction.followup.send(
            f"📊 Live scoreboard posted in {channel.mention}. It updates every {config.POLL_MINUTES:g} minutes.{note}",
            ephemeral=True)

    # ---------- competition ----------
    END_HELP = {"days": "How many days it lasts (e.g. 7)", "hours": "Extra hours (e.g. 12)",
                "end": f"Or an exact end, like 2027-01-15 20:00 or 1/15 8:00 PM ({config.TIMEZONE})"}

    @admin.command(name="start", description="Start a new competition (resets all scores)")
    @app_commands.describe(**END_HELP)
    async def start(self, interaction: discord.Interaction,
                    days: app_commands.Range[float, 0.0, 365.0] | None = None,
                    hours: app_commands.Range[float, 0.0, 8760.0] | None = None,
                    end: str | None = None):
        if self.engine.active:
            return await interaction.response.send_message("A competition is already running. Use `/admin stop` first.", ephemeral=True)
        if not self.db.players():
            return await interaction.response.send_message("Add teams and players first.", ephemeral=True)
        try:
            ends_at = scoring.resolve_end(days, hours, end)
        except ValueError as e:
            return await interaction.response.send_message(f"⚠️ {e}", ephemeral=True)
        await interaction.response.defer()
        problems = await self.engine.start_competition(ends_at)
        msg = f"🚀 Competition started! It ends <t:{ends_at}:f> (<t:{ends_at}:R>). Everyone's current XP is the starting line."
        if not self.db.get("channel"):
            msg += "\nTip: set an announcement channel with `/admin channel`."
        if not self.db.get("scoreboard_message"):
            msg += "\nTip: post a live scoreboard with `/admin scoreboard`."
        if problems:
            msg += "\n⚠️ Problems with some players:\n" + "\n".join(f"• {p}" for p in problems)
        await interaction.followup.send(msg[:2000])

    @admin.command(name="end-time", description="Change when the running competition ends")
    @app_commands.describe(days="New length: days from now", hours="New length: extra hours from now",
                           end=END_HELP["end"])
    async def end_time(self, interaction: discord.Interaction,
                       days: app_commands.Range[float, 0.0, 365.0] | None = None,
                       hours: app_commands.Range[float, 0.0, 8760.0] | None = None,
                       end: str | None = None):
        if not self.engine.active:
            return await interaction.response.send_message("No competition is running. Use `/admin start`.", ephemeral=True)
        try:
            ends_at = scoring.resolve_end(days, hours, end)
        except ValueError as e:
            return await interaction.response.send_message(f"⚠️ {e}", ephemeral=True)
        await interaction.response.defer()
        await self.engine.set_end(ends_at)
        await interaction.followup.send(f"⏰ The competition now ends <t:{ends_at}:f> (<t:{ends_at}:R>).")

    @admin.command(name="stop", description="End the competition now: final points are awarded and the winner announced")
    async def stop(self, interaction: discord.Interaction, confirm: bool):
        if not confirm:
            return await interaction.response.send_message("Nothing changed. Set `confirm` to True to end it now.", ephemeral=True)
        if not self.engine.active:
            return await interaction.response.send_message("No competition is running.", ephemeral=True)
        await interaction.response.defer()
        await self.engine.end_now()
        await interaction.followup.send("🏁 Competition ended. Final results were announced.")

    @admin.command(name="scoring", description="See or change how points are awarded")
    @app_commands.describe(
        placement="Points by player place, best first, e.g. 10,8,6,5,4,3,2,1",
        team_xp_bonus="Bonus for the teams with the most total XP, e.g. 10,5,3",
        milestone_xp="Team XP per milestone point, e.g. 10000000 (0 = no milestones)")
    async def scoring_cmd(self, interaction: discord.Interaction, placement: str | None = None,
                          team_xp_bonus: str | None = None,
                          milestone_xp: app_commands.Range[int, 0, 10_000_000_000] | None = None):
        for label, value in (("placement", placement), ("team_xp_bonus", team_xp_bonus)):
            if value is not None and not all(x.strip().isdigit() for x in value.split(",") if x.strip()):
                return await interaction.response.send_message(
                    f"⚠️ `{label}` should be whole numbers separated by commas, like `10,8,6`.", ephemeral=True)
        if placement is not None:
            self.db.set("placement_points", placement)
        if team_xp_bonus is not None:
            self.db.set("team_xp_bonus", team_xp_bonus)
        if milestone_xp is not None:
            if self.engine.active and milestone_xp:
                # keep milestones already paid out: only future crossings of the new size score
                for t in self.db.teams():
                    self.db.set_team_milestones(t["id"], t["total_gained"] // milestone_xp)
            self.db.set("milestone_xp", milestone_xp)
        changed = any(v is not None for v in (placement, team_xp_bonus, milestone_xp))
        e = embeds.scoring_embed(self.db)
        e.title = "🧮 Scoring updated" if changed else "🧮 Current scoring"
        await interaction.response.send_message(embed=e)
        if changed:
            await self.engine.update_scoreboard()

    @admin.command(name="refresh", description="Check everyone's XP right now")
    async def refresh(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        await self.engine.poll_without_finish()
        await interaction.followup.send("🔄 XP updated.", ephemeral=True)

    @admin.command(name="check", description="Check that every player's XP can be tracked")
    async def check(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        lines = []
        for p in self.db.players():
            try:
                data = await self.engine.api.get_player(p["uuid"])
                ok = data["visible"]
                lines.append(f"{'✅' if ok else '⚠️'} {p['username']}" + ("" if ok else " — character data hidden")
                             + (" · 🔐 verified" if p["verified"] else " · not verified"))
            except WynnError as e:
                lines.append(f"❌ {p['username']} — {e}")
            await asyncio.sleep(config.REQUEST_DELAY)
        await interaction.followup.send("\n".join(lines)[:2000] or "No players yet.", ephemeral=True)

    @admin.command(name="points", description="Manually add or remove points (for corrections)")
    @app_commands.autocomplete(team=team_autocomplete)
    async def points(self, interaction: discord.Interaction, team: str, amount: int, reason: str | None = None):
        t = self.db.team_by_name(team)
        if not t:
            return await interaction.response.send_message("No such team.", ephemeral=True)
        self.db.add_team_points(t["id"], amount, reason or "Manual adjustment")
        await interaction.response.send_message(
            f"{'➕' if amount >= 0 else '➖'} {abs(amount)} point(s) for **{t['name']}**" + (f": {reason}" if reason else "."))
        await self.engine.update_scoreboard()

    # ---------- bounties ----------
    @admin.command(name="bounty-create", description="Post a bounty worth custom points")
    @app_commands.describe(
        title="Short name, like 'Weekend grind'",
        kind="How it's won",
        points="Points the winner's team gets",
        xp_goal="For 'First to gain an XP goal': XP needed, like 5000000",
        hours="How long it stays open (required for 'Most XP'; optional otherwise)",
        description="Extra details (for manual bounties, say what to do)")
    @app_commands.choices(kind=BOUNTY_KINDS)
    async def bounty_create(self, interaction: discord.Interaction, title: str, kind: app_commands.Choice[str],
                            points: app_commands.Range[int, 1, 1000],
                            xp_goal: app_commands.Range[int, 1, 10_000_000_000] | None = None,
                            hours: app_commands.Range[float, 0.25, 720.0] | None = None,
                            description: str | None = None):
        if kind.value == "first_to" and not xp_goal:
            return await interaction.response.send_message("'First to gain an XP goal' needs `xp_goal`.", ephemeral=True)
        if kind.value == "most_xp" and not hours:
            return await interaction.response.send_message("'Most XP before a deadline' needs `hours`.", ephemeral=True)
        if kind.value != "manual" and not self.engine.active:
            return await interaction.response.send_message(
                "XP bounties only track XP while the competition is running. Start it first, or use a manual bounty.",
                ephemeral=True)
        ends_at = int(time.time() + hours * 3600) if hours else None
        bid = self.db.create_bounty(title[:80], (description or "")[:300] or None, kind.value,
                                    xp_goal if kind.value == "first_to" else None, points, ends_at)
        b = self.db.bounty(bid)
        await interaction.response.send_message(f"🎯 Bounty **#{bid} {b['title']}** posted.", ephemeral=True)
        await self.engine.announce(discord.Embed(title="🎯 New bounty!", description=embeds.bounty_line(self.db, b),
                                                 color=0xE67E22))
        await self.engine.update_scoreboard()

    @admin.command(name="bounty-award", description="Give a bounty to a player (for manual bounties, or to override)")
    @app_commands.autocomplete(bounty=bounty_autocomplete, player=player_autocomplete)
    async def bounty_award(self, interaction: discord.Interaction, bounty: int, player: str):
        b, p = self.db.bounty(bounty), self.db.player_by_name(player)
        if not b or b["status"] != "active":
            return await interaction.response.send_message("That bounty isn't open.", ephemeral=True)
        if not p:
            return await interaction.response.send_message("No such player.", ephemeral=True)
        await interaction.response.send_message(f"Awarded **{b['title']}** to **{p['username']}**.", ephemeral=True)
        await self.engine.award_bounty(b, p)
        await self.engine.update_scoreboard()

    @admin.command(name="bounty-cancel", description="Cancel an open bounty")
    @app_commands.autocomplete(bounty=bounty_autocomplete)
    async def bounty_cancel(self, interaction: discord.Interaction, bounty: int):
        b = self.db.bounty(bounty)
        if not b or b["status"] != "active":
            return await interaction.response.send_message("That bounty isn't open.", ephemeral=True)
        self.db.finish_bounty(b["id"], "cancelled")
        await interaction.response.send_message(f"✖️ Cancelled bounty **{b['title']}**.")
        await self.engine.update_scoreboard()

    # ---------- team challenges ----------
    @admin.command(name="challenge-create", description="Pit two teams against each other for custom points")
    @app_commands.describe(team_a="First team", team_b="Second team", hours="How long the challenge lasts",
                           points="Points the team with more XP wins", title="Optional name, like 'Friday showdown'")
    @app_commands.autocomplete(team_a=team_autocomplete, team_b=team_autocomplete)
    async def challenge_create(self, interaction: discord.Interaction, team_a: str, team_b: str,
                               hours: app_commands.Range[float, 0.25, 720.0],
                               points: app_commands.Range[int, 1, 1000], title: str | None = None):
        a, b = self.db.team_by_name(team_a), self.db.team_by_name(team_b)
        if not a or not b or a["id"] == b["id"]:
            return await interaction.response.send_message("Pick two different existing teams.", ephemeral=True)
        if not self.engine.active:
            return await interaction.response.send_message("Start the competition first so XP is being tracked.", ephemeral=True)
        cid = self.db.create_challenge((title or "")[:80] or None, a["id"], b["id"], points, int(time.time() + hours * 3600))
        c = self.db.challenge(cid)
        await interaction.response.send_message(f"⚔️ Challenge #{cid} created.", ephemeral=True)
        pings = " ".join(f"<@&{t['role_id']}>" for t in (a, b) if t.get("role_id"))
        e = discord.Embed(title="⚔️ New team challenge!", color=0xED4245,
                          description=embeds.challenge_line(self.db, c) + f"\n\nWhichever team gains more XP "
                                      f"in the next **{hours:g} hours** wins **{points} point(s)**.")
        await self.engine.announce(e, content=pings or None)
        await self.engine.update_scoreboard()

    @admin.command(name="challenge-cancel", description="Cancel a team challenge")
    @app_commands.autocomplete(challenge=challenge_autocomplete)
    async def challenge_cancel(self, interaction: discord.Interaction, challenge: int):
        c = self.db.challenge(challenge)
        if not c or c["status"] != "active":
            return await interaction.response.send_message("That challenge isn't running.", ephemeral=True)
        self.db.finish_challenge(c["id"], "cancelled")
        await interaction.response.send_message(f"✖️ Cancelled challenge #{c['id']}.")
        await self.engine.update_scoreboard()


async def setup(bot):
    await bot.add_cog(Admin(bot))
