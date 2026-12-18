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


async def add_player(bot, guild, team, minecraft_name, member: discord.Member | None, self_join: bool) -> str:
    """Add a Wynncraft player to a team. Returns the message to show (success or why not)."""
    db, engine = bot.db, bot.engine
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
    # Their current XP is the starting line; only XP earned after joining counts.
    for cuuid, ch in data["characters"].items():
        if ch["xp"] is not None and ch["level"] is not None:
            db.save_snapshot(data["uuid"], cuuid, ch)
    db.update_player(data["uuid"], visible=int(data["visible"]), online=int(data["online"]))

    lines = [f"✅ **{data['username']}** joined **{team['name']}**!"]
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
