"""Joining teams and managing team roles. Shared by /join, the Join button and admin commands."""
import logging

import discord

import config
from wynn import AmbiguousPlayer, PlayerNotFound, WynnError

log = logging.getLogger("actions")

ROLE_HELP = ("Give the bot the **Manage Roles** permission and drag its role above the team roles "
             "in Server Settings → Roles.")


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
