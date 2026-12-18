"""Builds every embed the bot shows, so slash commands, buttons and the live scoreboard match."""
import time

import discord

import achievements as A
import config
import scoring
from utils import fmt_xp, medal

BLURPLE = 0x5865F2


def comp_name(db) -> str:
    return db.get("competition_name") or config.DEFAULT_COMPETITION_NAME


def branded(db, e: discord.Embed) -> discord.Embed:
    """Put the competition's name in small text above the title."""
    return e.set_author(name=comp_name(db))


def last_checked(db, e):
    last = db.get("last_poll")
    if last:
        e.add_field(name="\u200b", value=f"-# XP last checked <t:{last}:R>", inline=False)
    return e


def badges(db, subject, limit=None):
    keys = [a["key"] for a in db.achievements_of(subject) if a["key"] in A.ACHIEVEMENTS]
    return " ".join(A.ACHIEVEMENTS[k][0] for k in keys[:limit])


def round_xp(db):
    rnd = db.current_round()
    if not rnd:
        return None, {}
    return rnd, {g["uuid"]: g["gained"] for g in db.round_gains(rnd["id"])}


def prediction_lock_time(rnd):
    return int(rnd["started_at"] + (rnd["ends_at"] - rnd["started_at"]) * config.PREDICTION_LOCK_FRACTION)


def chunk_fields(e, title, lines):
    """Add lines as one or more fields, staying under Discord's 1024-character field limit."""
    chunk, first = [], True
    for line in lines + [None]:
        if line is None or len("\n".join(chunk + [line])) > 1024:
            if chunk or line is None:
                e.add_field(name=title if first else "\u200b", value="\n".join(chunk) or "—", inline=False)
                first = False
            chunk = []
        if line is not None:
            chunk.append(line)
    return e


# ---------- standings ----------
def ends_line(db, engine):
    end = engine.ends_at
    if engine.active and end:
        return f"Ends <t:{end}:R> (<t:{end}:f>)"
    if db.get("final_scored") == "1":
        return "Finished · final results"
    return "Not running right now"


def score_detail(t):
    parts = []
    if t["earned"]:
        parts.append(f"{t['earned']} banked")
    if t["placement"]:
        parts.append(f"{t['placement']} placings")
    if t["bonus"]:
        parts.append(f"{t['bonus']} XP bonus")
    return " + ".join(parts) or "no points yet"


def leaderboard(db, engine):
    teams = scoring.standings(db)
    e = branded(db, discord.Embed(title="🏆 Team leaderboard", color=teams[0]["color"] if teams else BLURPLE))
    if not teams:
        e.description = "No teams yet."
        return e
    final = db.get("final_scored") == "1"
    lines = []
    for i, t in enumerate(teams):
        lines.append(f"{medal(i)} **{t['name']}** — **{t['score']} pts**{'' if final else ' (projected)'}\n"
                     f"  {score_detail(t)} · {fmt_xp(t['total_gained'])} XP · {t['size']}/{config.MAX_TEAM_SIZE} players")
    e.description = "\n".join(lines)
    e.add_field(name="⏰ Competition", value=ends_line(db, engine), inline=False)
    if engine.active:
        e.add_field(name="\u200b", inline=False,
                    value="-# Projected = banked points + what current player placings and the team XP bonus "
                          "would give if it ended now. See `/rules`.")
    return last_checked(db, e)


def players_board(db, limit=15):
    ranking = scoring.player_ranking(db)
    teams = {t["id"]: t["name"] for t in db.teams()}
    e = branded(db, discord.Embed(title="👤 Player leaderboard", color=BLURPLE))
    e.description = "\n".join(
        f"{medal(p['place'])} **{p['username']}** · {teams.get(p['team_id'], '?')} · {fmt_xp(p['total_gained'])} XP"
        + (f" · +{p['place_points']} pts" if p["place_points"] else "")
        for p in ranking[:limit]) or "Nobody has earned XP yet."
    return last_checked(db, e)


def today(db, engine, top_n=10):
    day = db.current_round()
    if not day or not engine.active:
        return branded(db, discord.Embed(title="☀️ Today", color=0x99AAB5,
                                         description=f"{comp_name(db)} isn't running right now."))
    gains = db.round_gains(day["id"])
    teams = {t["id"]: t for t in db.teams()}
    lock = prediction_lock_time(day)
    pred_note = f" · 🔮 predictions close <t:{lock}:R>" if time.time() < lock else ""
    e = branded(db, discord.Embed(title=f"☀️ Day {day['number']}", color=0xF1C40F,
                                  description=f"Today's top earner gets the daily highlight · "
                                              f"day ends <t:{day['ends_at']}:R>{pred_note}"))
    top = [g for g in gains if g["gained"] > 0][:top_n]
    e.add_field(name="Top earners today", inline=False, value="\n".join(
        f"{medal(i)} **{g['username']}** · {teams[g['team_id']]['name']} · {fmt_xp(g['gained'])}"
        for i, g in enumerate(top)) or "Nobody has earned XP today yet.")
    team_xp = {}
    for g in gains:
        team_xp[g["team_id"]] = team_xp.get(g["team_id"], 0) + g["gained"]
    ranked = sorted(teams.values(), key=lambda t: -team_xp.get(t["id"], 0))
    e.add_field(name="Team XP today", inline=False, value="\n".join(
        f"{medal(i)} **{t['name']}** · {fmt_xp(team_xp.get(t['id'], 0))}" for i, t in enumerate(ranked)) or "—")
    e.add_field(name="⏰ Competition", value=ends_line(db, engine), inline=False)
    return last_checked(db, e)


def teams_overview(db):
    teams = scoring.standings(db)
    e = branded(db, discord.Embed(title="👥 Teams", color=BLURPLE))
    if not teams:
        e.description = "No teams yet."
    for t in teams[:25]:
        members = db.players(t["id"])
        role = f"<@&{t['role_id']}>\n" if t.get("role_id") else ""
        e.add_field(name=f"{t['name']} · {t['score']} pts ({len(members)}/{config.MAX_TEAM_SIZE})", inline=True,
                    value=role + ("\n".join(p["username"] for p in members) or "*no players yet*"))
    return e


def team(db, t):
    standings = scoring.standings(db)
    t = next(x for x in standings if x["id"] == t["id"])
    rank = [x["id"] for x in standings].index(t["id"])
    places = {p["uuid"]: p for p in scoring.player_ranking(db)}
    day, dxp = round_xp(db)
    members = db.players(t["id"])
    final = db.get("final_scored") == "1"
    e = discord.Embed(title=f"{medal(rank)} {t['name']}", color=t["color"],
                      description=f"**{t['score']} pts**{'' if final else ' (projected)'} · {score_detail(t)}\n"
                                  f"{fmt_xp(t['total_gained'])} XP total")
    e.set_author(name=comp_name(db))
    lines = []
    for p in members:
        status = "🟢" if p["online"] else "⚫"
        mention = f" <@{p['discord_id']}>" if p["discord_id"] else ""
        hidden = " ⚠️ *hidden*" if not p["visible"] else ""
        lock = " 🔐" if p["verified"] else ""
        pl = places.get(p["uuid"])
        place = f"{medal(pl['place'])} +{pl['place_points']} pts" if pl else "unranked"
        lines.append(f"{status} **{p['username']}**{lock}{mention}{hidden}\n"
                     f"  {fmt_xp(p['total_gained'])} XP · {place} · today {fmt_xp(dxp.get(p['uuid'], 0))} "
                     f"{badges(db, 'p:' + p['uuid'], 8)}")
    e.add_field(name=f"Players ({len(members)}/{config.MAX_TEAM_SIZE})", value="\n".join(lines) or "*none*", inline=False)
    step = scoring.settings(db)["milestone_xp"]
    if step:
        nxt = (t["total_gained"] // step + 1) * step
        e.add_field(name="🎯 Next milestone", value=f"{fmt_xp(nxt)} XP ({fmt_xp(nxt - t['total_gained'])} to go)", inline=True)
    online = [p["username"] for p in members if p["online"]]
    e.add_field(name="Online now", value=", ".join(online) or "Nobody", inline=True)
    for c in db.active_challenges():
        if t["id"] in (c["team_a"], c["team_b"]):
            other = db.team(c["team_b"] if c["team_a"] == t["id"] else c["team_a"])
            prog = db.challenge_progress(c["id"])
            e.add_field(name=f"⚔️ Challenge vs {other['name'] if other else '?'}", inline=False,
                        value=f"{fmt_xp(prog[t['id']])} vs {fmt_xp(prog.get(other['id'], 0) if other else 0)} · "
                              f"{c['points']} pts · ends <t:{c['ends_at']}:R>")
    team_badges = [A.label(a["key"]) for a in db.achievements_of(f"t:{t['id']}") if a["key"] in A.ACHIEVEMENTS]
    if team_badges:
        e.add_field(name="Team achievements", value="\n".join(team_badges), inline=False)
    return last_checked(db, e)


def player(db, p):
    t = db.team(p["team_id"])
    day, dxp = round_xp(db)
    pl = next((x for x in scoring.player_ranking(db) if x["uuid"] == p["uuid"]), None)
    where = ("🟢 online" + (f" on {p['server']}" if p["server"] else "")) if p["online"] else "⚫ offline"
    e = discord.Embed(title=p["username"] + (" 🔐" if p["verified"] else ""), color=t["color"],
                      description=f"Team **{t['name']}** · {where}"
                                  + ("\n🔐 Verified Wynncraft account" if p["verified"] else "\n-# Not verified · `/verify`"))
    e.set_author(name=comp_name(db))
    e.set_thumbnail(url=f"https://mc-heads.net/avatar/{p['uuid']}/64")
    e.add_field(name="XP gained", value=fmt_xp(p["total_gained"]), inline=True)
    e.add_field(name="Place", inline=True,
                value=f"{medal(pl['place'])} · worth {pl['place_points']} pts" if pl else "Not ranked yet")
    e.add_field(name="Today", value=fmt_xp(dxp.get(p["uuid"], 0)), inline=True)
    e.add_field(name="Best day", value=fmt_xp(p["best_round"]), inline=True)
    e.add_field(name="Top of the day", value=f"{p['round_wins']}×", inline=True)
    snaps = sorted(db.snapshots(p["uuid"]).values(), key=lambda c: -(c["level"] or 0))
    if snaps:
        e.add_field(name="Characters", inline=False, value="\n".join(
            f"{c['class']} · lvl {c['level']} ({c['xp_percent']}%)" for c in snaps[:8]))
    earned = [A.label(a["key"]) for a in db.achievements_of(f"p:{p['uuid']}") if a["key"] in A.ACHIEVEMENTS]
    e.add_field(name=f"Achievements ({len(earned)}/{sum(1 for v in A.ACHIEVEMENTS.values() if v[3] == 'player')})",
                value="\n".join(earned) or "None yet", inline=False)
    if not p["visible"]:
        e.add_field(name="⚠️ Hidden profile", inline=False,
                    value="This player's Wynncraft privacy settings hide character data, so their XP can't be tracked.")
    return last_checked(db, e)


def compare(db, a, b):
    st = {t["id"]: t for t in scoring.standings(db)}
    a, b = st[a["id"]], st[b["id"]]
    places = scoring.player_ranking(db)

    def summary(t):
        members = [p for p in places if p["team_id"] == t["id"]]
        best = members[0] if members else None
        n_badges = len(db.achievements_of(f"t:{t['id']}")) + sum(
            len(db.achievements_of(f"p:{p['uuid']}")) for p in db.players(t["id"]))
        top = f"{best['username']} ({medal(best['place'])})" if best else "—"
        return (f"**{t['score']} pts**\n{score_detail(t)}\n{fmt_xp(t['total_gained'])} XP\n"
                f"Best player: {top}\nAchievements: {n_badges}")

    if a["score"] != b["score"]:
        lead = a if a["score"] > b["score"] else b
        verdict = f"**{lead['name']}** leads by {abs(a['score'] - b['score'])} point(s)."
    else:
        verdict = "Dead even on points."
    e = discord.Embed(title=f"⚔️ {a['name']} vs {b['name']}", description=verdict, color=0xED4245)
    e.add_field(name=a["name"], value=summary(a), inline=True)
    e.add_field(name=b["name"], value=summary(b), inline=True)
    return last_checked(db, e)


def achievements_all(db):
    e = discord.Embed(title="🏅 Achievements", color=0xFEE75C)
    for scope, title in (("player", "Player achievements"), ("team", "Team achievements")):
        lines = []
        for k, (emoji, name, desc, s) in A.ACHIEVEMENTS.items():
            if s != scope:
                continue
            holders = db.achievement_holders(k)
            names = []
            for h in holders[:3]:
                if h["subject"].startswith("p:"):
                    pl = db.player(h["subject"][2:])
                    names.append(pl["username"] if pl else "?")
                else:
                    tm = db.team(int(h["subject"][2:]))
                    names.append(tm["name"] if tm else "?")
            more = f" +{len(holders) - 3}" if len(holders) > 3 else ""
            who = f" · *{', '.join(names)}{more}*" if names else ""
            lines.append(f"{emoji} **{name}** — {desc}{who}")
        chunk_fields(e, title, lines)
    return e


def achievements_player(db, p):
    have = {a["key"] for a in db.achievements_of(f"p:{p['uuid']}")}
    e = discord.Embed(title=f"🏅 {p['username']}'s achievements ({len(have)})", color=0xFEE75C)
    e.description = "\n".join(f"{'✅' if k in have else '🔒'} {emoji} **{name}** — {desc}"
                              for k, (emoji, name, desc, scope) in A.ACHIEVEMENTS.items() if scope == "player")
    return e


def history(db):
    days = db.past_rounds(15)
    e = branded(db, discord.Embed(title="📜 Daily highlights", color=BLURPLE))
    e.description = "\n".join(
        f"**Day {d['number']}** · " + (f"☀️ {d['winner_name']} ({d['team_name']}) · {fmt_xp(d['winner_gain'])}"
                                      if d["winner_name"] else "nobody played")
        for d in days) or "No days have finished yet."
    return e


def scoring_embed(db):
    return discord.Embed(title="🧮 How points work", color=BLURPLE, description=scoring.describe(db))


def rules(db, engine):
    end = engine.ends_at
    when = f"ends <t:{end}:f>" if engine.active and end else "runs for a set time chosen by the admins"
    verify = ("• Joining needs a Wynncraft sign-in, so nobody can claim an account that isn't theirs. 🔐 = verified. "
              "Already on a team? Use `/verify`.\n"
              if engine.bot.oauth.enabled and db.get("require_verification", "1") == "1" else "")
    return discord.Embed(title=f"📖 How {comp_name(db)} works", color=BLURPLE, description=(
        f"• Teams of up to **{config.MAX_TEAM_SIZE}** race to earn Wynncraft combat XP. The competition {when}.\n"
        f"• The bot checks everyone's XP every {config.POLL_MINUTES:g} minutes.\n"
        "• The team with the **most points** at the end wins (ties go to the team with more XP).\n\n"
        f"{scoring.describe(db)}\n\n"
        "• The leaderboard shows **projected** points: what you'd finish with if it ended now.\n"
        "• Every day at midnight the bot posts the **top earner of the day** (bragging rights).\n"
        "• **Predictions**: guess today's top earner before predictions close. Correct picks climb the "
        "`/predictions` leaderboard (no team points).\n"
        "• Join a team with `/join` or the **Join a team** button. You can only be on one team.\n"
        + verify +
        "• Achievements are for bragging rights. See `/achievements`.\n"
        "• Your Wynncraft profile must allow character data to be seen, or your XP can't be counted."))


# ---------- bounties & challenges ----------
def bounty_line(db, b):
    if b["kind"] == "first_to":
        prog = db.bounty_progress(b["id"])
        lead = prog[0] if prog and prog[0]["gain"] > 0 else None
        how = f"First to gain **{fmt_xp(b['goal'])} XP**"
        status = f"Closest: {lead['username']} ({fmt_xp(lead['gain'])})" if lead else "Nobody has started yet"
    elif b["kind"] == "most_xp":
        prog = db.bounty_progress(b["id"])
        lead = prog[0] if prog and prog[0]["gain"] > 0 else None
        how = "Most XP gained before it ends"
        status = f"Leading: {lead['username']} ({fmt_xp(lead['gain'])})" if lead else "Nobody has started yet"
    else:
        how, status = "Judged by the admins", ""
    ends = f" · ends <t:{b['ends_at']}:R>" if b["ends_at"] else ""
    desc = f"\n  *{b['description']}*" if b["description"] else ""
    return f"🎯 **{b['title']}** · **{b['points']} pts**{ends}{desc}\n  {how}" + (f" · {status}" if status else "")


def challenge_line(db, c):
    a, b = db.team(c["team_a"]), db.team(c["team_b"])
    if not a or not b:
        return None
    prog = db.challenge_progress(c["id"])
    title = f" — {c['title']}" if c["title"] else ""
    return (f"⚔️ **{a['name']}** {fmt_xp(prog[a['id']])} vs {fmt_xp(prog[b['id']])} **{b['name']}**{title}\n"
            f"  Most XP wins **{c['points']} pts** · ends <t:{c['ends_at']}:R>")


def bounties(db):
    e = discord.Embed(title="🎯 Bounties & challenges", color=0xE67E22)
    lines = [bounty_line(db, b) for b in db.active_bounties()]
    chunk_fields(e, "Open bounties", lines or ["None right now."])
    clines = [l for l in (challenge_line(db, c) for c in db.active_challenges()) if l]
    chunk_fields(e, "Team challenges", clines or ["None right now."])
    recent = db.recent_bounties(3)
    if recent:
        rl = []
        for b in recent:
            if b["status"] == "done":
                w = db.player(b["winner_uuid"]) if b["winner_uuid"] else None
                t = db.team(b["winner_team_id"]) if b["winner_team_id"] else None
                rl.append(f"✅ {b['title']} → {w['username'] if w else '?'} ({t['name'] if t else '?'})")
            else:
                rl.append(f"✖️ {b['title']} ({b['status']})")
        e.add_field(name="Recently closed", value="\n".join(rl), inline=False)
    return last_checked(db, e)


# ---------- predictions ----------
def predictions(db, viewer_id=None):
    e = discord.Embed(title="🔮 Predictions", color=0x9B59B6)
    rnd = db.current_round()
    if rnd:
        preds = db.predictions_for_round(rnd["id"])
        counts = {}
        for pr in preds:
            counts[pr["player_uuid"]] = counts.get(pr["player_uuid"], 0) + 1
        lock = prediction_lock_time(rnd)
        status = f"close <t:{lock}:R>" if time.time() < lock else "are closed for today"
        lines = [f"Who will be **today's top earner** (day {rnd['number']})? Predictions {status}."]
        for uuid, n in sorted(counts.items(), key=lambda kv: -kv[1])[:8]:
            pl = db.player(uuid)
            lines.append(f"• **{pl['username'] if pl else '?'}** · {n} pick(s)")
        if viewer_id:
            mine = db.prediction(rnd["id"], viewer_id)
            if mine:
                pl = db.player(mine["player_uuid"])
                lines.append(f"\nYour pick: **{pl['username'] if pl else '?'}**")
        e.description = "\n".join(lines)
    board = db.predictor_leaderboard(10)
    e.add_field(name="Best predictors", inline=False, value="\n".join(
        f"{medal(i)} <@{r['discord_id']}> · {r['correct']}/{r['total']} correct"
        + (f" · 🔥{r['streak']}" if r["streak"] >= 2 else "")
        for i, r in enumerate(board)) or "No predictions scored yet.")
    return e


# ---------- live scoreboard ----------
def scoreboard(db, engine):
    teams = scoring.standings(db)
    final = db.get("final_scored") == "1"
    e = discord.Embed(title=f"📊 {comp_name(db)} · {'Final results' if final else 'Live scoreboard'}",
                      color=teams[0]["color"] if teams else BLURPLE)
    e.description = "\n".join(
        f"{medal(i)} **{t['name']}** — **{t['score']} pts** · {fmt_xp(t['total_gained'])} XP"
        for i, t in enumerate(teams)) or "No teams yet."
    e.add_field(name="⏰ Competition", value=ends_line(db, engine), inline=False)
    tmap = {t["id"]: t["name"] for t in teams}
    ranking = scoring.player_ranking(db)[:5]
    if ranking:
        e.add_field(name="👤 Top players", inline=False, value="\n".join(
            f"{medal(p['place'])} **{p['username']}** · {tmap.get(p['team_id'], '?')} · {fmt_xp(p['total_gained'])}"
            for p in ranking))
    day = db.current_round()
    if day and engine.active:
        gains = [g for g in db.round_gains(day["id"]) if g["gained"] > 0][:3]
        if gains:
            e.add_field(name=f"☀️ Today (day {day['number']})", inline=False, value="\n".join(
                f"{medal(i)} **{g['username']}** · {fmt_xp(g['gained'])}" for i, g in enumerate(gains)))
    extras = [bounty_line(db, b).split("\n")[0] for b in db.active_bounties()[:3]]
    extras += [l.split("\n")[0] for l in (challenge_line(db, c) for c in db.active_challenges()[:3]) if l]
    if extras:
        e.add_field(name="🎯 Bounties & challenges", value="\n".join(extras)[:1024], inline=False)
    e.add_field(name="\u200b", inline=False,
                value=(f"-# {'Projected points · ' if not final else ''}updates every {config.POLL_MINUTES:g} minutes · "
                       f"last update <t:{int(time.time())}:R> · use the buttons below"))
    return e
