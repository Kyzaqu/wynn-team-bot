"""Competition logic: XP tracking, days, scoring, alerts and achievements."""
import asyncio
import logging
import time

import discord

import achievements as A
import config
import scoring
from embeds import comp_name
from utils import fmt_xp, medal

log = logging.getLogger("engine")


def char_gain(old, new) -> int:
    """XP a character earned between two snapshots.

    The API reports `xp` and `xpPercent` (progress through the current level). If `xp`
    drops after a level-up, it is per-level XP, so we add what was left of the old level
    (estimated from xpPercent) to the new XP. If it only grows, it is total XP.
    """
    if new["level"] is None or new["xp"] is None:
        return 0
    if old is None:
        return int(new["xp"])  # a character created during the competition
    if old["xp"] is None or old["level"] is None or new["level"] < old["level"]:
        return 0
    if new["xp"] >= old["xp"]:
        return int(new["xp"] - old["xp"])
    if new["level"] > old["level"]:
        pct = old["xp_percent"] or 0
        needed = old["xp"] * 100 / pct if pct > 0 else old["xp"]
        return int(max(0, needed - old["xp"]) + new["xp"])
    return 0


class Engine:
    def __init__(self, bot, db, api):
        self.bot = bot
        self.db = db
        self.api = api
        self.lock = asyncio.Lock()
        self._scoreboard_msg = None
        self._last_dm = {}  # discord_id -> time of last overtake DM

    # --- state ---
    @property
    def active(self) -> bool:
        return self.db.get("active") == "1"

    @property
    def ends_at(self):
        return scoring.ends_at(self.db)

    # --- announcements ---
    async def announce(self, embed: discord.Embed, content: str | None = None):
        channel_id = self.db.get("channel")
        if not channel_id:
            return
        channel = self.bot.get_channel(int(channel_id))
        if channel is None:
            try:
                channel = await self.bot.fetch_channel(int(channel_id))
            except discord.HTTPException:
                log.warning("Announcement channel %s not found", channel_id)
                return
        try:
            await channel.send(content=content, embed=embed,
                               allowed_mentions=discord.AllowedMentions(users=True, roles=True, everyone=False))
        except discord.HTTPException as e:
            log.warning("Could not post announcement: %s", e)

    async def announce_achievements(self, unlocked):
        """unlocked: list of (subject, key)."""
        for subject, key in unlocked:
            emoji, name, desc, _ = A.ACHIEVEMENTS[key]
            if subject.startswith("p:"):
                p = self.db.player(subject[2:])
                if not p:
                    continue
                team = self.db.team(p["team_id"])
                who = f"**{p['username']}**" + (f" (<@{p['discord_id']}>)" if p["discord_id"] else "")
                color = team["color"] if team else 0
                text = f"{who} of **{team['name'] if team else '?'}** unlocked **{emoji} {name}**\n*{desc}*"
            else:
                team = self.db.team(int(subject[2:]))
                if not team:
                    continue
                color = team["color"]
                text = f"Team **{team['name']}** unlocked **{emoji} {name}**\n*{desc}*"
            await self.announce(discord.Embed(title="🏆 Achievement unlocked!", description=text, color=color))

    def grant(self, subject, key, unlocked, day_number=None):
        if self.db.grant(subject, key, day_number):
            unlocked.append((subject, key))

    # --- polling ---
    async def refresh_player(self, player, day, unlocked):
        """Fetch one player, store their characters and count any XP gained (only while a day is open)."""
        data = await self.api.get_player(player["uuid"])
        uuid = player["uuid"]
        self.db.update_player(uuid, username=data["username"] or player["username"],
                              visible=int(data["visible"]), online=int(data["online"]), server=data["server"])
        snaps = self.db.snapshots(uuid)
        had_baseline = bool(snaps)
        for cuuid, ch in data["characters"].items():
            if ch["xp"] is None or ch["level"] is None:
                continue
            old = snaps.get(cuuid)
            if day is not None and (old is not None or had_baseline):
                gained = char_gain(old, ch)
                self.db.add_gain(day["id"], uuid, cuuid, gained)
                if old is not None and ch["level"] > (old["level"] or 0):
                    self.grant(f"p:{uuid}", "level_up", unlocked, day["number"])
                    if ch["level"] >= config.MAX_LEVEL:
                        self.grant(f"p:{uuid}", "max_level", unlocked, day["number"])
            self.db.save_snapshot(uuid, cuuid, ch)
        return data

    async def poll(self):
        """Scheduled check: update XP, run alerts/bounties/challenges, roll the day, end the competition."""
        await self._cycle(allow_finish=True)

    async def poll_without_finish(self):
        await self._cycle(allow_finish=False)

    async def _cycle(self, allow_finish):
        async with self.lock:
            if not self.active:
                return
            day = self.db.current_round()
            before_players = scoring.player_ranking(self.db)
            before_teams = scoring.standings(self.db)
            unlocked = []
            for p in self.db.players():
                try:
                    await self.refresh_player(p, day, unlocked)
                except Exception as e:  # one bad lookup shouldn't stop the rest
                    log.warning("Could not update %s: %s", p["username"], e)
                await asyncio.sleep(config.REQUEST_DELAY)
            await self._milestones()
            after_players = scoring.player_ranking(self.db)
            if day:
                self._check_live_achievements(day, after_players, unlocked)
            self.db.set("last_poll", int(time.time()))
            self._record_history()
            await self.announce_achievements(unlocked)
            await self._overtakes(before_players, after_players, before_teams, scoring.standings(self.db))
            await self._check_bounties()
            await self._check_challenges()
            if allow_finish and day and time.time() >= day["ends_at"]:
                await self._finish_day(day)
        await self.update_scoreboard()

    def _record_history(self, ts=None):
        """Store the projected score (what the leaderboard shows) for the charts."""
        self.db.record_history(ts)
        ts = int(ts or time.time())
        for t in scoring.standings(self.db):
            self.db.x("UPDATE history SET points=? WHERE ts=? AND kind='t' AND ref=?", (t["score"], ts, str(t["id"])))

    # --- milestones: live points for team XP ---
    async def _milestones(self):
        step = scoring.settings(self.db)["milestone_xp"]
        if not step:
            return
        unlocked = []
        for t in self.db.teams():
            reached = t["total_gained"] // step
            if reached > t["milestones"]:
                new = reached - t["milestones"]
                self.db.set_team_milestones(t["id"], reached)
                self.db.add_team_points(t["id"], new, f"Milestone: {fmt_xp(reached * step)} team XP")
                self.grant(f"t:{t['id']}", "t_on_board", unlocked)
                await self.announce(discord.Embed(
                    title="🎯 Milestone reached!",
                    description=(f"**{t['name']}** passed **{fmt_xp(reached * step)} XP** as a team: "
                                 f"**+{new} point{'s' if new > 1 else ''}**!"),
                    color=t["color"]))
        await self.announce_achievements(unlocked)

    def _check_live_achievements(self, day, ranking, unlocked):
        n = day["number"]
        for p in self.db.players():
            subj = f"p:{p['uuid']}"
            for threshold, key in A.XP_MILESTONES:
                if p["total_gained"] >= threshold:
                    self.grant(subj, key, unlocked, n)
            if self.db.player_round_gain(day["id"], p["uuid"]) >= A.BIG_DAY_XP:
                self.grant(subj, "big_day", unlocked, n)
            if self.db.chars_with_gain(p["uuid"]) >= A.MULTICLASS_CHARS:
                self.grant(subj, "multiclass", unlocked, n)
            if p["passes"] >= A.CLIMBER_PASSES:
                self.grant(subj, "climber", unlocked, n)
        if len(ranking) >= 2 and ranking[0]["place"] == 0 and ranking[1]["place"] != 0:
            self.grant(f"p:{ranking[0]['uuid']}", "front_runner", unlocked, n)
        for t in self.db.teams():
            if t["total_gained"] >= A.TEAM_XP_GOAL:
                self.grant(f"t:{t['id']}", "t_hive_mind", unlocked, n)

    # --- overtake alerts ---
    async def _overtakes(self, before, after, teams_before, teams_after):
        teams = {t["id"]: t for t in self.db.teams()}
        end = self.ends_at or 0
        left = end - time.time()
        urgent = "🚨 **Final hour!** " if 0 < left <= 3600 else ""

        # passes, for the Climber achievement
        old_pos = {p["uuid"]: i for i, p in enumerate(before)}
        new_pos = {p["uuid"]: i for i, p in enumerate(after)}
        for p in after:
            o = old_pos.get(p["uuid"], len(before))
            n = new_pos[p["uuid"]]
            passed = sum(1 for q in before if old_pos[q["uuid"]] < o and new_pos.get(q["uuid"], 10**9) > n)
            if passed:
                self.db.update_player(p["uuid"], passes=self.db.player(p["uuid"])["passes"] + passed)

        # new #1 player
        if before and after and after[0]["uuid"] != before[0]["uuid"] and after[0]["place"] == 0 \
                and (len(after) < 2 or after[1]["place"] != 0):
            new, old = after[0], before[0]
            old_now = next((p for p in after if p["uuid"] == old["uuid"]), old)
            e = discord.Embed(
                title="⚡ New #1 player!",
                description=(f"{urgent}**{new['username']}** ({teams[new['team_id']]['name']}) overtook "
                             f"**{old['username']}** ({teams[old['team_id']]['name']}) for the top spot.\n"
                             f"{fmt_xp(new['total_gained'])} vs {fmt_xp(old_now['total_gained'])} XP"
                             + (f" · ends <t:{end}:R>" if end else "")),
                color=teams[new["team_id"]]["color"])
            ping = f"<@{old['discord_id']}> you've lost the top spot!" if old.get("discord_id") else None
            await self.announce(e, content=ping)

        # new leading team
        if teams_before and teams_after and teams_after[0]["id"] != teams_before[0]["id"] \
                and (teams_before[0]["score"] > 0 or teams_before[0]["total_gained"] > 0):
            new, old = teams_after[0], teams_before[0]
            old_now = next((t for t in teams_after if t["id"] == old["id"]), old)
            if new["score"] != old_now["score"] or new["total_gained"] != old_now["total_gained"]:
                role = f"<@&{new['role_id']}>" if new.get("role_id") else None
                await self.announce(discord.Embed(
                    title="👑 New team in the lead!",
                    description=(f"{urgent}**{new['name']}** took the lead from **{old['name']}**: "
                                 f"{new['score']} vs {old_now['score']} projected points."),
                    color=new["color"]), content=role)

        # direct messages for people who turned on /alerts
        subs = self.db.alert_subs()
        if not subs:
            return
        for p in self.db.players():
            did = p["discord_id"]
            if not did or did not in subs or p["uuid"] not in old_pos:
                continue
            o, n = old_pos[p["uuid"]], new_pos.get(p["uuid"], len(after))
            if n <= o or time.time() - self._last_dm.get(did, 0) < config.ALERT_COOLDOWN_MINUTES * 60:
                continue
            passers = [q for q in after[:n] if old_pos.get(q["uuid"], 10**9) > o]
            if not passers:
                continue
            above = after[n - 1]
            mine = after[n]["total_gained"] if n < len(after) else 0
            names = ", ".join(f"**{q['username']}** ({teams[q['team_id']]['name']})" for q in passers[:3])
            msg = (f"⚠️ {names} just passed you. You're now **#{n + 1}**, "
                   f"{fmt_xp(above['total_gained'] - mine)} XP behind {above['username']}."
                   + (f" The competition ends <t:{end}:R>." if end else "")
                   + "\n-# Turn these off with /alerts")
            try:
                user = self.bot.get_user(did) or await self.bot.fetch_user(did)
                await user.send(msg)
                self._last_dm[did] = time.time()
            except discord.HTTPException:
                pass  # DMs closed

    # --- bounties ---
    async def _check_bounties(self):
        now = time.time()
        for b in self.db.active_bounties():
            if b["kind"] in ("first_to", "most_xp"):
                prog = self.db.bounty_progress(b["id"])
                top = prog[0] if prog and prog[0]["gain"] > 0 else None
                if b["kind"] == "first_to" and top and top["gain"] >= (b["goal"] or 0):
                    await self.award_bounty(b, self.db.player(top["uuid"]))
                    continue
                if b["kind"] == "most_xp" and b["ends_at"] and now >= b["ends_at"]:
                    if top:
                        await self.award_bounty(b, self.db.player(top["uuid"]))
                    else:
                        await self.expire_bounty(b)
                    continue
            if b["ends_at"] and now >= b["ends_at"]:
                await self.expire_bounty(b)

    async def award_bounty(self, b, p):
        team = self.db.team(p["team_id"])
        self.db.finish_bounty(b["id"], "done", p["uuid"], team["id"])
        self.db.add_team_points(team["id"], b["points"], f"Bounty: {b['title']}")
        unlocked = []
        self.grant(f"p:{p['uuid']}", "bounty_hunter", unlocked)
        who = f"**{p['username']}**" + (f" (<@{p['discord_id']}>)" if p["discord_id"] else "")
        await self.announce(discord.Embed(
            title=f"🎯 Bounty claimed: {b['title']}",
            description=f"{who} claimed the bounty and won **{b['points']} point(s)** for **{team['name']}**!",
            color=team["color"]))
        await self.announce_achievements(unlocked)

    async def expire_bounty(self, b):
        self.db.finish_bounty(b["id"], "expired")
        await self.announce(discord.Embed(title=f"⌛ Bounty expired: {b['title']}",
                                          description="Nobody claimed it in time.", color=0x99AAB5))

    # --- team challenges ---
    async def _check_challenges(self):
        for c in self.db.active_challenges():
            if time.time() < c["ends_at"]:
                continue
            await self.resolve_challenge(c)

    async def resolve_challenge(self, c):
        a, b = self.db.team(c["team_a"]), self.db.team(c["team_b"])
        if not a or not b:
            self.db.finish_challenge(c["id"], "cancelled")
            return
        prog = self.db.challenge_progress(c["id"])
        ga, gb = prog[a["id"]], prog[b["id"]]
        title = f" — {c['title']}" if c["title"] else ""
        if ga == gb:
            self.db.finish_challenge(c["id"], "done", None, ga, gb)
            desc, color = f"It's a draw at {fmt_xp(ga)} XP each. No points awarded.", 0x99AAB5
        else:
            win, lose = (a, b) if ga > gb else (b, a)
            self.db.finish_challenge(c["id"], "done", win["id"], ga, gb)
            self.db.add_team_points(win["id"], c["points"], f"Challenge vs {lose['name']}")
            unlocked = []
            self.grant(f"t:{win['id']}", "t_duelist", unlocked)
            await self.announce_achievements(unlocked)
            desc = (f"**{win['name']}** beat **{lose['name']}** "
                    f"({fmt_xp(max(ga, gb))} vs {fmt_xp(min(ga, gb))} XP) and won **{c['points']} point(s)**!")
            color = win["color"]
        await self.announce(discord.Embed(title=f"⚔️ Challenge over: {a['name']} vs {b['name']}{title}",
                                          description=desc, color=color))

    # --- live scoreboard ---
    async def update_scoreboard(self):
        channel_id, message_id = self.db.get("scoreboard_channel"), self.db.get("scoreboard_message")
        if not channel_id or not message_id:
            return
        import embeds
        from views import PanelView
        try:
            msg = self._scoreboard_msg
            if msg is None or msg.id != int(message_id):
                channel = self.bot.get_channel(int(channel_id)) or await self.bot.fetch_channel(int(channel_id))
                msg = await channel.fetch_message(int(message_id))
                self._scoreboard_msg = msg
            await msg.edit(embed=embeds.scoreboard(self.db, self), view=PanelView())
        except discord.NotFound:
            log.info("Scoreboard message was deleted; stopping updates")
            self.db.set("scoreboard_message", None)
            self._scoreboard_msg = None
        except discord.HTTPException as e:
            log.warning("Could not update scoreboard: %s", e)

    # --- days ---
    async def _finish_day(self, day, final=False):
        """Close a day: daily highlights, predictions, day achievements. Then open the next day or finish."""
        db = self.db
        gains = db.round_gains(day["id"])
        top = gains[0]["gained"] if gains else 0
        winners = [g for g in gains if g["gained"] == top and top > 0]
        winner_ids = {w["uuid"] for w in winners}
        unlocked = []
        n = day["number"]
        for g in gains:
            p = db.player(g["uuid"])
            db.update_player(g["uuid"],
                             round_wins=p["round_wins"] + (1 if g["uuid"] in winner_ids else 0),
                             active_streak=p["active_streak"] + 1 if g["gained"] > 0 else 0,
                             best_round=max(p["best_round"], g["gained"]))
            if g["uuid"] in winner_ids:
                self.grant(f"p:{g['uuid']}", "top_of_day", unlocked, n)
            if p["active_streak"] + 1 >= A.DAILY_GRIND_DAYS and g["gained"] > 0:
                self.grant(f"p:{g['uuid']}", "daily_grind", unlocked, n)
        for t in db.teams():
            members = [g for g in gains if g["team_id"] == t["id"]]
            if members and all(m["gained"] > 0 for m in members):
                self.grant(f"t:{t['id']}", "t_full_squad", unlocked, n)

        preds = db.predictions_for_round(day["id"])
        correct = []
        for pr in preds:
            ok = pr["player_uuid"] in winner_ids
            db.record_prediction_result(pr["discord_id"], ok)
            if ok:
                correct.append(pr["discord_id"])

        db.end_round(day["id"], winners[0]["uuid"] if winners else None, top if winners else 0)
        if top > 0:  # skip the post for a day nobody played
            e = self.day_embed(day, gains, winners)
            if preds:
                who = ", ".join(f"<@{d}>" for d in correct[:15]) + (" …" if len(correct) > 15 else "")
                e.add_field(name="🔮 Predictions", inline=False,
                            value=f"{len(correct)} of {len(preds)} called it" + (f": {who}" if correct else "."))
            await self.announce(e)
        await self.announce_achievements(unlocked)

        end = self.ends_at  # None only for a competition started by an older version
        if final or (end and time.time() >= end):
            await self.finish_competition()
        else:
            start = day["ends_at"]
            if start < time.time() - 3600:  # the bot was offline for a while: start the new day now
                start = time.time()
            db.start_round(n + 1, start, scoring.day_end(start, end or start + 3650 * 86400))

    def day_embed(self, day, gains, winners):
        teams = {t["id"]: t for t in self.db.teams()}
        names = ", ".join(f"**{w['username']}** ({teams[w['team_id']]['name']})" for w in winners)
        e = discord.Embed(title=f"☀️ Day {day['number']} highlights",
                          description=f"Top earner of the day: {names} with **{fmt_xp(winners[0]['gained'])} XP**!",
                          color=teams[winners[0]["team_id"]]["color"])
        e.set_author(name=comp_name(self.db))
        top = [g for g in gains if g["gained"] > 0][:5]
        e.add_field(name="Top earners today", inline=False, value="\n".join(
            f"{medal(i)} **{g['username']}** · {teams[g['team_id']]['name']} · {fmt_xp(g['gained'])}"
            for i, g in enumerate(top)))
        team_xp = {}
        for g in gains:
            team_xp[g["team_id"]] = team_xp.get(g["team_id"], 0) + g["gained"]
        e.add_field(name="Overall standings", inline=False, value="\n".join(
            f"{medal(i)} **{t['name']}** · {t['score']} pts · +{fmt_xp(team_xp.get(t['id'], 0))} XP today"
            for i, t in enumerate(scoring.standings(self.db))))
        end = self.ends_at
        if end and end > time.time():
            e.add_field(name="\u200b", value=f"-# The competition ends <t:{end}:R> (<t:{end}:f>)", inline=False)
        return e

    # --- start / change end / finish ---
    async def start_competition(self, ends_at: int):
        """Reset scores, record everyone's starting XP and start the clock."""
        async with self.lock:
            self.db.reset_competition()
            problems = []
            for p in self.db.players():
                try:
                    data = await self.refresh_player(p, None, [])
                    if not data["visible"]:
                        problems.append(f"{p['username']}: character data is hidden by their Wynncraft privacy settings")
                except Exception as e:
                    problems.append(f"{p['username']}: {e}")
                await asyncio.sleep(config.REQUEST_DELAY)
            now = time.time()
            self.db.set("ends_at", int(ends_at))
            self.db.start_round(1, now, scoring.day_end(now, ends_at))
            self.db.set("active", 1)
            self.db.set("started_at", int(now))
            self.db.set("last_poll", int(now))
            self._record_history(now)
        await self.announce(discord.Embed(
            title=f"🚀 {comp_name(self.db)} has started!",
            description=(f"Earn as much XP as you can! The competition ends <t:{int(ends_at)}:R> "
                         f"(<t:{int(ends_at)}:f>).\n\n{scoring.describe(self.db)}\n\n"
                         "Use `/leaderboard`, `/today` and `/team` to follow along."),
            color=0x57F287))
        await self.update_scoreboard()
        return problems

    async def set_end(self, ends_at: int):
        async with self.lock:
            self.db.set("ends_at", int(ends_at))
            day = self.db.current_round()
            if day:
                self.db.x("UPDATE rounds SET ends_at=? WHERE id=?",
                          (scoring.day_end(day["started_at"], ends_at), day["id"]))
        await self.announce(discord.Embed(
            title="⏰ End time changed",
            description=f"{comp_name(self.db)} now ends <t:{int(ends_at)}:R> (<t:{int(ends_at)}:f>).",
            color=0xFEE75C))
        await self.update_scoreboard()

    async def end_now(self):
        """Admin stop: take a last XP reading, then score and close the competition."""
        await self.poll_without_finish()
        async with self.lock:
            if not self.active:
                return
            self.db.set("ends_at", int(time.time()))
            day = self.db.current_round()
            if day:
                await self._finish_day(day, final=True)
            else:
                await self.finish_competition()
        await self.update_scoreboard()

    async def finish_competition(self):
        """Award placement points and the team XP bonus, then announce the winner."""
        db = self.db
        if not self.active:
            return
        unlocked = []
        if db.get("final_scored") != "1":
            for p in scoring.player_ranking(db):
                if p["place_points"]:
                    db.add_team_points(p["team_id"], p["place_points"], f"#{p['place'] + 1} player: {p['username']}")
                if p["place"] == 0:
                    self.grant(f"p:{p['uuid']}", "mvp", unlocked)
                if p["place"] <= 2:
                    self.grant(f"p:{p['uuid']}", "podium", unlocked)
            for t in scoring.standings(db):
                if t["bonus"]:
                    db.add_team_points(t["id"], t["bonus"], "Team XP bonus")
            db.set("final_scored", 1)
        db.set("active", 0)
        day = db.current_round()
        if day:
            db.end_round(day["id"], None, 0)
        self._record_history()
        teams = scoring.standings(db)
        if not teams:
            return
        best = teams[0]["score"]
        champs = [t for t in teams if t["score"] == best]
        if len(champs) > 1:  # tie-break on total XP
            most = max(t["total_gained"] for t in champs)
            champs = [t for t in champs if t["total_gained"] == most]
        for t in champs:
            self.grant(f"t:{t['id']}", "t_champions", unlocked)
        if len(champs) == 1:
            desc = f"🏆 **{champs[0]['name']}** wins {comp_name(db)} with **{best} points**!"
            if teams[1:] and teams[1]["score"] == best:
                desc += " (Won on total XP after a points tie.)"
        else:
            desc = "🤝 It's a tie between " + " and ".join(f"**{t['name']}**" for t in champs) + f" on **{best} points**!"
        e = discord.Embed(title=f"🎉 {comp_name(db)} is over!", description=desc, color=champs[0]["color"])
        e.add_field(name="Final standings", inline=False, value="\n".join(
            f"{medal(i)} **{t['name']}** · **{t['score']} pts** · {fmt_xp(t['total_gained'])} XP"
            for i, t in enumerate(teams)))
        ranking = scoring.player_ranking(db)[:5]
        if ranking:
            tmap = {t["id"]: t["name"] for t in teams}
            e.add_field(name="Top players", inline=False, value="\n".join(
                f"{medal(p['place'])} **{p['username']}** · {tmap.get(p['team_id'], '?')} · "
                f"{fmt_xp(p['total_gained'])} XP · +{p['place_points']} pts" for p in ranking))
        await self.announce(e)
        await self.announce_achievements(unlocked)
        await self.update_scoreboard()

    async def run_forever(self):
        """Background loop: poll every POLL_MINUTES, and right when a day or the competition ends."""
        await self.bot.wait_until_ready()
        while not self.bot.is_closed():
            try:
                await self.poll()
            except Exception:
                log.exception("Poll failed")
            delay = config.POLL_MINUTES * 60
            day = self.db.current_round()
            if self.active and day:
                delay = max(5.0, min(delay, day["ends_at"] - time.time() + 5))
            await asyncio.sleep(delay)
