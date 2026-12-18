"""Joining teams and managing team roles. Shared by /join, the Join button and admin commands."""
import logging

import discord

import config
from wynn import AmbiguousPlayer, PlayerNotFound, WynnError

log = logging.getLogger("actions")

ROLE_HELP = ("Give the bot the **Manage Roles** permission and drag its role above the team roles "
             "in Server Settings → Roles.")
CHANNEL_HELP = "Give the bot the **Manage Channels** permission in Server Settings → Roles."
CATEGORY_NAME = "Teams"


async def ensure_team_role(guild: discord.Guild, db, team) -> tuple[discord.Role | None, str | None]:
    """Return the team's role, creating it if it doesn't exist yet."""
    if team.get("role_id"):
        role = guild.get_role(team["role_id"])
        if role:
            return role, None
    try:
        role = await guild.create_role(name=team["name"], colour=discord.Colour(team["color"]),
                                       mentionable=True, hoist=True, reason="Wynncraft competition team")
    except discord.Forbidden:
        return None, f"I couldn't create a role for **{team['name']}**. {ROLE_HELP}"
    except discord.HTTPException as e:
        return None, f"Couldn't create the team role: {e}"
    db.set_team_role(team["id"], role.id)
    return role, None


async def give_team_role(guild, db, member: discord.Member, team) -> str | None:
    role, warn = await ensure_team_role(guild, db, team)
    if not role:
        return warn
    try:
        await member.add_roles(role, reason="Joined competition team")
    except discord.Forbidden:
        return f"I couldn't give {member.mention} the {role.mention} role. {ROLE_HELP}"
    return None


async def remove_team_role(guild, db, discord_id, team) -> None:
    if not guild or not discord_id or not team or not team.get("role_id"):
        return
    role = guild.get_role(team["role_id"])
    if not role:
        return
    try:
        member = guild.get_member(discord_id) or await guild.fetch_member(discord_id)
        await member.remove_roles(role, reason="Left competition team")
    except discord.HTTPException:
        pass


def verification_required(bot) -> bool:
    return bot.oauth.enabled and bot.db.get("require_verification", "1") == "1"


# ---------- team channels ----------
def _slug(name: str) -> str:
    out = "".join(c.lower() if c.isalnum() else "-" for c in name)
    while "--" in out:
        out = out.replace("--", "-")
    return out.strip("-")[:90] or "team"


def team_overwrites(guild: discord.Guild, role: discord.Role | None):
    """Private to the team: hidden from everyone, open to the team role and the bot."""
    ow = {guild.default_role: discord.PermissionOverwrite(view_channel=False)}
    if role:
        ow[role] = discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True,
                                               connect=True, speak=True, stream=True)
    ow[guild.me] = discord.PermissionOverwrite(view_channel=True, send_messages=True, embed_links=True,
                                               manage_channels=True, manage_permissions=True, connect=True)
    return ow


async def _teams_category(guild: discord.Guild, db):
    cid = db.get("teams_category_id")
    cat = guild.get_channel(int(cid)) if cid else None
    if isinstance(cat, discord.CategoryChannel):
        return cat
    cat = discord.utils.get(guild.categories, name=CATEGORY_NAME)
    if cat is None:
        cat = await guild.create_category(CATEGORY_NAME, reason="Competition team channels")
    db.set("teams_category_id", cat.id)
    return cat


def team_channels(guild, team):
    text = guild.get_channel(team["text_channel_id"]) if team.get("text_channel_id") else None
    voice = guild.get_channel(team["voice_channel_id"]) if team.get("voice_channel_id") else None
    return text, voice


async def create_team_channels(guild: discord.Guild, db, team) -> tuple[list, str | None]:
    """Make whichever of the team's text and voice channels are missing. Returns (channels, warning)."""
    team = db.team(team["id"])
    role, warn = await ensure_team_role(guild, db, team)
    team = db.team(team["id"])
    text, voice = team_channels(guild, team)
    made = []
    try:
        cat = await _teams_category(guild, db)
        ow = team_overwrites(guild, role)
        if text is None:
            text = await guild.create_text_channel(_slug(team["name"]), category=cat, overwrites=ow,
                                                   topic=f"Private channel for team {team['name']}",
                                                   reason="Competition team channel")
            made.append(text)
        if voice is None:
            voice = await guild.create_voice_channel(f"{team['name']} VC"[:100], category=cat, overwrites=ow,
                                                     reason="Competition team channel")
            made.append(voice)
    except discord.Forbidden:
        return made, f"I couldn't create channels for **{team['name']}**. {CHANNEL_HELP}"
    except discord.HTTPException as e:
        return made, f"Couldn't create the team channels: {e}"
    owned = bool(team["channels_owned"]) or bool(made)
    db.set_team_channels(team["id"], text.id if text else None, voice.id if voice else None, owned)
    if made and text in made:
        try:
            await text.send(embed=discord.Embed(
                title=f"Welcome to {team['name']}'s private channel",
                description="Only your team (and the admins) can see this channel and its voice chat. Plan away!",
                color=team["color"]))
        except discord.HTTPException:
            pass
    return made, warn


async def link_team_channels(guild, db, team, text=None, voice=None, make_private=True) -> str | None:
    """Use channels the admin already made. Optionally lock them to the team role."""
    team = db.team(team["id"])
    cur_text, cur_voice = team_channels(guild, team)
    text, voice = text or cur_text, voice or cur_voice
    db.set_team_channels(team["id"], text.id if text else None, voice.id if voice else None, False)
    if make_private:
        role, warn = await ensure_team_role(guild, db, db.team(team["id"]))
        if warn:
            return warn
        try:
            for ch in (text, voice):
                if ch:
                    await ch.edit(overwrites=team_overwrites(guild, role), reason="Competition team channel")
        except discord.Forbidden:
            return f"I linked the channels but couldn't change their permissions. {CHANNEL_HELP}"
    return None


async def sync_team_channel_permissions(guild, db, team) -> None:
    """After a team's role changes, point its channels at the new role."""
    team = db.team(team["id"])
    role = guild.get_role(team["role_id"]) if team.get("role_id") else None
    for ch in team_channels(guild, team):
        if ch:
            try:
                await ch.edit(overwrites=team_overwrites(guild, role), reason="Competition team role changed")
            except discord.HTTPException:
                pass


async def delete_team_channels(guild, db, team) -> str | None:
    """Delete the team's channels if the bot created them; leave channels the admin linked alone."""
    if not team.get("channels_owned"):
        return None
    failed = False
    for ch in team_channels(guild, team):
        if ch:
            try:
                await ch.delete(reason="Competition team deleted")
            except discord.HTTPException:
                failed = True
    return "I couldn't delete the team's channels; remove them by hand." if failed else None


async def welcome_to_team(guild, db, team, member, username):
    """Say hello in the team's private channel when someone joins."""
    if not guild or not member:
        return
    text, _ = team_channels(guild, db.team(team["id"]))
    if text:
        try:
            await text.send(f"👋 Welcome {member.mention} (**{username}**) to **{team['name']}**!",
                            allowed_mentions=discord.AllowedMentions(users=True))
        except discord.HTTPException:
            pass


async def add_player(bot, guild, team, minecraft_name, member: discord.Member | None, self_join: bool,
                     verified: bool = False) -> str:
    """Add a Wynncraft player to a team. Returns the message to show (success or why not).
    `minecraft_name` may be a UUID; sign-ins pass the UUID Wynncraft confirmed, with verified=True."""
    db, engine = bot.db, bot.engine
    if self_join and not verified and verification_required(bot):
        return "🔐 This server requires signing in with Wynncraft to join. Use the **Join a team** button or `/join`."
    if self_join and db.get("joining", "1") != "1":
        return "🔒 Joining is closed right now. Ask an admin if you need to be added."
    if member:
        existing = db.player_by_discord(member.id)
        if existing:
            current = db.team(existing["team_id"])
            who = "You're" if self_join else f"{member.mention} is"
            return f"{who} already on **{current['name']}** as **{existing['username']}**. Players can only be on one team."
    team = db.team(team["id"])  # fresh size count
    if team["size"] >= config.MAX_TEAM_SIZE:
        return f"**{team['name']}** is full ({config.MAX_TEAM_SIZE}/{config.MAX_TEAM_SIZE})."
    try:
        data = await engine.api.get_player(minecraft_name.strip())
    except PlayerNotFound:
        return f"Wynncraft has no player called **{minecraft_name}**. Check the spelling."
    except AmbiguousPlayer as e:
        return ("Several Wynncraft accounts match that name. Use your UUID instead:\n"
                + "\n".join(f"`{u}`" for u in e.uuids[:10]))
    except WynnError as e:
        return f"Couldn't reach Wynncraft: {e}"
    taken = db.player(data["uuid"])
    if taken:
        other = db.team(taken["team_id"])
        return f"**{data['username']}** is already on **{other['name']}**."

    db.add_player(data["uuid"], data["username"], team["id"], member.id if member else None)
    if verified:
        db.update_player(data["uuid"], verified=1)
    # Their current XP is the starting line; only XP earned after joining counts.
    for cuuid, ch in data["characters"].items():
        if ch["xp"] is not None and ch["level"] is not None:
            db.save_snapshot(data["uuid"], cuuid, ch)
    db.update_player(data["uuid"], visible=int(data["visible"]), online=int(data["online"]))

    lines = [f"✅ **{data['username']}** joined **{team['name']}**!" + (" 🔐 Account verified." if verified else "")]
    if member and guild:
        warn = await give_team_role(guild, db, member, team)
        if warn:
            lines.append(f"⚠️ {warn}")
        await welcome_to_team(guild, db, team, member, data["username"])
    if not data["visible"]:
        lines.append("⚠️ Wynncraft privacy settings are hiding this player's character data, so their XP "
                     "can't be counted until character data is allowed in their Wynncraft account's API settings.")
    if engine.active:
        lines.append("XP earned from now on counts for the team.")
    await engine.update_scoreboard()
    return "\n".join(lines)


async def _member(guild, discord_id):
    if not guild or not discord_id:
        return None
    try:
        return guild.get_member(discord_id) or await guild.fetch_member(discord_id)
    except discord.HTTPException:
        return None


async def complete_sign_in(bot, attempt, profiles) -> tuple[bool, str]:
    """Act on a finished Wynncraft sign-in. Returns (success, message for the player)."""
    db, engine = bot.db, bot.engine
    if not profiles:
        return False, ("Your Wynncraft account has no Minecraft account linked to it. Join Wynncraft once "
                       "with your Minecraft account, then try again.")
    prof = profiles[0]  # the primary account
    note = ""
    if len(profiles) > 1:
        note = (f"\nYou have {len(profiles)} Minecraft accounts linked; I used your primary one, **{prof['username']}**. "
                "To use another, make it your primary account on wynncraft.com and sign in again.")
    did = attempt["discord_id"]
    guild = bot.get_guild(attempt["guild_id"]) if attempt.get("guild_id") else None
    member = await _member(guild, did)
    mine = db.player_by_discord(did)
    existing = db.player(prof["uuid"])

    # Account already in the competition
    if existing:
        if existing["discord_id"] == did:
            db.update_player(existing["uuid"], verified=1)
            return True, f"🔐 Verified! **{existing['username']}** is confirmed as your account." + note
        if mine:
            return False, (f"You're registered as **{mine['username']}**, but you signed in as **{prof['username']}**. "
                           "Sign in with the account you're registered with, or ask an admin to fix your registration." + note)
        if existing["verified"] and existing["discord_id"]:
            return False, (f"**{prof['username']}** is already verified by another Discord account. "
                           "If that's wrong, ask an admin.")
        # Unverified claim by someone else (or an admin-added player with no Discord link): the real owner takes it.
        team = db.team(existing["team_id"])
        previous = existing["discord_id"]
        if previous:
            await remove_team_role(guild, db, previous, team)
        db.set_discord(existing["uuid"], did, verified=True)
        if member:
            await give_team_role(guild, db, member, team)
            await welcome_to_team(guild, db, team, member, existing["username"])
        if previous:
            await engine.announce(discord.Embed(
                title="🔐 Account claim corrected",
                description=(f"<@{did}> proved they own **{existing['username']}**, which <@{previous}> had claimed. "
                             f"The spot on **{team['name']}** now belongs to <@{did}>."), color=0xFEE75C))
        return True, (f"🔐 Verified! You're now linked to **{existing['username']}** on **{team['name']}**."
                      + (" Your account was claimed by someone else before, so it has been handed back to you." if previous else "")
                      + note)

    # Account not in the competition yet
    if attempt["purpose"] == "verify":
        if mine:
            return False, (f"You're registered as **{mine['username']}**, but you signed in as **{prof['username']}**. "
                           "Sign in with the account you're registered with." + note)
        return False, f"**{prof['username']}** isn't in the competition yet. Use **Join a team** to sign up." + note
    if mine:
        return False, f"You're already on a team as **{mine['username']}**. Players can only be on one team."
    team = db.team(attempt["team_id"]) if attempt.get("team_id") else None
    if not team:
        return False, "That team no longer exists. Pick another team and sign in again."
    if not member:
        return False, "I couldn't find you in the server. Make sure you're still a member and try again."
    msg = await add_player(bot, guild, team, prof["uuid"], member, self_join=True, verified=True)
    ok = msg.startswith("✅")
    if ok:
        await engine.announce(discord.Embed(
            description=f"➕ {member.mention} joined **{team['name']}** as **{prof['username']}** 🔐",
            color=team["color"]))
    return ok, msg + note


async def tell_player(bot, attempt, message):
    """Send the sign-in result to Discord: as a reply to the button press if still possible, else by DM."""
    interaction = attempt.get("interaction")
    if interaction is not None:
        try:
            await interaction.followup.send(message, ephemeral=True)
            return
        except discord.HTTPException:
            pass  # interaction expired (15 minutes)
    try:
        user = bot.get_user(attempt["discord_id"]) or await bot.fetch_user(attempt["discord_id"])
        await user.send(message)
    except discord.HTTPException:
        log.info("Couldn't tell %s the sign-in result", attempt["discord_id"])
