"""Competition logic: XP tracking, rounds, scoring and achievements."""
import asyncio
import logging
import time

import discord

import achievements as A
from embeds import comp_name
import config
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
    def round_hours(self) -> float:
        return float(self.db.get("round_hours", config.DEFAULT_ROUND_HOURS))

    @property
    def rounds_total(self) -> int:
        return int(self.db.get("rounds_total", 0))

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

    def grant(self, subject, key, unlocked, round_number=None):
        if self.db.grant(subject, key, round_number):
            unlocked.append((subject, key))

    # --- polling ---
    async def refresh_player(self, player, round_row, unlocked):
        """Fetch one player, store their characters and count any XP gained."""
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
            if round_row is not None and (old is not None or had_baseline):
                gained = char_gain(old, ch)
                self.db.add_gain(round_row["id"], uuid, cuuid, gained)
                if old is not None and ch["level"] > (old["level"] or 0):
                    self.grant(f"p:{uuid}", "level_up", unlocked, round_row["number"])
                    if ch["level"] >= config.MAX_LEVEL:
                        self.grant(f"p:{uuid}", "max_level", unlocked, round_row["number"])
            self.db.save_snapshot(uuid, cuuid, ch)
        return data

    async def poll(self):
        """Scheduled check: update XP, run alerts/bounties/challenges, close the round if it's over."""
        await self._cycle(allow_finish=True)

    async def poll_without_finish(self):
        await self._cycle(allow_finish=False)

    async def _cycle(self, allow_finish):
        async with self.lock:
            if not self.active:
                return
            rnd = self.db.current_round()
            before = self._ranking(rnd)
            unlocked = []
            for p in self.db.players():
                try:
                    await self.refresh_player(p, rnd, unlocked)
                except Exception as e:  # one bad lookup shouldn't stop the rest
                    log.warning("Could not update %s: %s", p["username"], e)
                await asyncio.sleep(config.REQUEST_DELAY)
            if rnd:
                self._check_xp_achievements(rnd, unlocked)
            self.db.set("last_poll", int(time.time()))
            self.db.record_history()
            await self.announce_achievements(unlocked)
            if rnd:
                await self._overtakes(rnd, before, self._ranking(rnd))
            await self._check_bounties()
            await self._check_challenges()
            if allow_finish and rnd and time.time() >= rnd["ends_at"]:
                await self._finish_round(rnd)
        await self.update_scoreboard()

    def _ranking(self, rnd):
        if not rnd:
            return []
        return [g for g in self.db.round_gains(rnd["id"]) if g["gained"] > 0]

    # --- overtake alerts ---
    async def _overtakes(self, rnd, before, after):
        if not after:
            return
        teams = {t["id"]: t for t in self.db.teams()}
        old_lead = before[0] if before else None
        new_lead = after[0]
        if old_lead and new_lead["uuid"] != old_lead["uuid"]:
            left = rnd["ends_at"] - time.time()
            old_p = self.db.player(old_lead["uuid"])
            old_gain = next((g["gained"] for g in after if g["uuid"] == old_lead["uuid"]), 0)
            urgent = "🚨 **Final hour!** " if 0 < left <= 3600 else ""
            e = discord.Embed(
                title="⚡ Lead change!",
                description=(f"{urgent}**{new_lead['username']}** ({teams[new_lead['team_id']]['name']}) overtook "
                             f"**{old_lead['username']}** ({teams[old_lead['team_id']]['name']}) for the lead in "
                             f"round {rnd['number']}.\n{fmt_xp(new_lead['gained'])} vs {fmt_xp(old_gain)} · "
                             f"round ends <t:{rnd['ends_at']}:R>"),
                color=teams[new_lead["team_id"]]["color"])
            ping = f"<@{old_p['discord_id']}> you've lost the lead!" if old_p and old_p["discord_id"] else None
            await self.announce(e, content=ping)

        # Direct messages for people who turned on /alerts
        subs = self.db.alert_subs()
        if not subs:
            return
        old_pos = {g["uuid"]: i for i, g in enumerate(before)}
        new_pos = {g["uuid"]: i for i, g in enumerate(after)}
        for p in self.db.players():
            did = p["discord_id"]
            if not did or did not in subs or p["uuid"] not in old_pos:
                continue
            o, n = old_pos[p["uuid"]], new_pos.get(p["uuid"], len(after))
            if n <= o:
                continue
            if time.time() - self._last_dm.get(did, 0) < config.ALERT_COOLDOWN_MINUTES * 60:
                continue
            passers = [g for g in after[:n] if old_pos.get(g["uuid"], 10**9) > o]
            if not passers:
                continue
            above = after[n - 1]
            mine = after[n]["gained"] if n < len(after) else 0
            names = ", ".join(f"**{g['username']}** ({teams[g['team_id']]['name']})" for g in passers[:3])
            msg = (f"⚠️ {names} just passed you in round {rnd['number']}. You're now **#{n + 1}**, "
                   f"{fmt_xp(above['gained'] - mine)} XP behind {above['username']}. "
                   f"The round ends <t:{rnd['ends_at']}:R>.\n-# Turn these off with /alerts")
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

    def _check_xp_achievements(self, rnd, unlocked):
        n = rnd["number"]
        for p in self.db.players():
            subj = f"p:{p['uuid']}"
            for threshold, key in A.XP_MILESTONES:
                if p["total_gained"] >= threshold:
                    self.grant(subj, key, unlocked, n)
            if self.db.player_round_gain(rnd["id"], p["uuid"]) >= A.BIG_ROUND_XP:
                self.grant(subj, "big_round", unlocked, n)
            if self.db.chars_with_gain(p["uuid"]) >= A.MULTICLASS_CHARS:
                self.grant(subj, "multiclass", unlocked, n)
        for t in self.db.teams():
            if t["total_gained"] >= A.TEAM_XP_GOAL:
                self.grant(f"t:{t['id']}", "t_hive_mind", unlocked, n)

    # --- rounds ---
    async def force_end_round(self):
        """Admin command: take a final reading and close the round now."""
        await self.poll_without_finish()
        async with self.lock:
            rnd = self.db.current_round()
            if rnd and self.active:
                await self._finish_round(rnd, early=True)
        await self.update_scoreboard()

    async def _finish_round(self, rnd, early=False):
        db = self.db
        gains = db.round_gains(rnd["id"])
        teams_before = {t["id"]: t for t in db.teams()}
        top = gains[0]["gained"] if gains else 0
        winners = [g for g in gains if g["gained"] == top and top > 0]
        unlocked = []
        n = rnd["number"]

        # last place before this round's points (only meaningful if teams aren't all level)
        pts = [t["points"] for t in teams_before.values()]
        last_place = {tid for tid, t in teams_before.items() if pts and t["points"] == min(pts) and min(pts) < max(pts)}

        # player stats and round achievements
        winner_ids = {w["uuid"] for w in winners}
        for g in gains:
            p = db.player(g["uuid"])
            subj = f"p:{g['uuid']}"
            won = g["uuid"] in winner_ids
            db.update_player(g["uuid"],
                             round_wins=p["round_wins"] + (1 if won else 0),
                             win_streak=p["win_streak"] + 1 if won else 0,
                             active_streak=p["active_streak"] + 1 if g["gained"] > 0 else 0,
                             best_round=max(p["best_round"], g["gained"]))
            p = db.player(g["uuid"])
            if p["active_streak"] >= A.CLOCKWORK_ROUNDS:
                self.grant(subj, "clockwork", unlocked, n)
            teammates = [x["gained"] for x in gains if x["team_id"] == g["team_id"] and x["uuid"] != g["uuid"]]
            if g["gained"] > 0 and teammates and 0 < sum(teammates) < g["gained"]:
                self.grant(subj, "carry", unlocked, n)
            if won:
                self.grant(subj, "round_win", unlocked, n)
                if n == 1 or not db.achievement_holders("first_blood"):
                    self.grant(subj, "first_blood", unlocked, n)
                if p["round_wins"] >= 3:
                    self.grant(subj, "hat_trick", unlocked, n)
                if p["round_wins"] >= 10:
                    self.grant(subj, "legend", unlocked, n)
                if p["win_streak"] >= 3:
                    self.grant(subj, "on_fire", unlocked, n)
                if len(winners) == 1 and len(gains) > 1 and gains[1]["gained"] > 0 \
                        and (top - gains[1]["gained"]) / top < A.PHOTO_FINISH_MARGIN:
                    self.grant(subj, "photo_finish", unlocked, n)
                if g["team_id"] in last_place:
                    self.grant(subj, "comeback", unlocked, n)

        # team points, streaks and achievements
        winning_teams = {w["team_id"] for w in winners}
        for w in winners:
            db.add_team_points(w["team_id"], config.POINTS_PER_ROUND_WIN, f"Won round {n}: {w['username']}")
        for tid, t in teams_before.items():
            streak = t["win_streak"] + 1 if tid in winning_teams else 0
            db.set_team_streak(tid, streak)
            if tid in winning_teams:
                self.grant(f"t:{tid}", "t_on_board", unlocked, n)
                if streak >= 3:
                    self.grant(f"t:{tid}", "t_dynasty", unlocked, n)
            members = [g for g in gains if g["team_id"] == tid]
            if members and all(m["gained"] > 0 for m in members):
                self.grant(f"t:{tid}", "t_full_squad", unlocked, n)

        # predictions
        preds = db.predictions_for_round(rnd["id"])
        correct = []
        for pr in preds:
            ok = pr["player_uuid"] in winner_ids
            db.record_prediction_result(pr["discord_id"], ok)
            if ok:
                correct.append(pr["discord_id"])

        db.end_round(rnd["id"], winners[0]["uuid"] if winners else None, top if winners else 0)
        db.record_history()
        result = self.round_result_embed(rnd, gains, winners, early)
        if preds:
            who = ", ".join(f"<@{d}>" for d in correct[:15]) + (" …" if len(correct) > 15 else "")
            result.add_field(name="🔮 Predictions", inline=False,
                             value=f"{len(correct)} of {len(preds)} called it" + (f": {who}" if correct else "."))
        await self.announce(result)
        await self.announce_achievements(unlocked)

        # next round, or the end of the competition
        if self.rounds_total and n >= self.rounds_total:
            await self.finish_competition()
        else:
            hours = self.round_hours
            start = rnd["ends_at"] if not early else time.time()
            end = start + hours * 3600
            if end <= time.time():
                start, end = time.time(), time.time() + hours * 3600
            new = db.start_round(n + 1, start, end)
            await self.announce(discord.Embed(
                title=f"⏱️ {comp_name(db)} · Round {new['number']} has started",
                description=f"Ends <t:{new['ends_at']}:R> (<t:{new['ends_at']}:f>). Most XP wins a point for their team!",
                color=0x5865F2))

    def round_result_embed(self, rnd, gains, winners, early=False):
        teams = {t["id"]: t for t in self.db.teams()}
        if winners:
            names = ", ".join(f"**{w['username']}** ({teams[w['team_id']]['name']})" for w in winners)
            desc = f"{names} earned the most XP with **{fmt_xp(winners[0]['gained'])}** " \
                   f"and won {'a point' if config.POINTS_PER_ROUND_WIN == 1 else f'{config.POINTS_PER_ROUND_WIN} points'} for their team!"
            color = teams[winners[0]["team_id"]]["color"]
        else:
            desc = "Nobody earned XP this round, so no point was awarded."
            color = 0x99AAB5
        if early:
            desc += "\n*(Round ended early by an admin.)*"
        e = discord.Embed(title=f"🏁 Round {rnd['number']} results", description=desc, color=color)
        e.set_author(name=comp_name(self.db))
        top = [g for g in gains if g["gained"] > 0][:5]
        if top:
            e.add_field(name="Top earners", inline=False, value="\n".join(
                f"{medal(i)} **{g['username']}** · {teams[g['team_id']]['name']} · {fmt_xp(g['gained'])}"
                for i, g in enumerate(top)))
        team_xp = {}
        for g in gains:
            team_xp[g["team_id"]] = team_xp.get(g["team_id"], 0) + g["gained"]
        e.add_field(name="Standings", inline=False, value="\n".join(
            f"{medal(i)} **{t['name']}** · {t['points']} pts · {fmt_xp(team_xp.get(t['id'], 0))} XP this round"
            for i, t in enumerate(self.db.teams())) or "No teams")
        return e

    async def start_competition(self, round_hours, rounds_total):
        """Reset scores, record everyone's starting XP and open round 1."""
        async with self.lock:
            self.db.reset_competition()
            self.db.set("round_hours", round_hours)
            self.db.set("rounds_total", rounds_total)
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
            rnd = self.db.start_round(1, now, now + round_hours * 3600)
            self.db.set("active", 1)
            self.db.set("started_at", int(now))
            self.db.set("last_poll", int(now))
            self.db.record_history(now)
        await self.announce(discord.Embed(
            title=f"🚀 {comp_name(self.db)} has started!",
            description=(f"Each round lasts **{round_hours:g} hours**"
                         + (f", for **{rounds_total} rounds**" if rounds_total else "")
                         + ". Whoever earns the most XP in a round wins a point for their team.\n"
                           f"Round 1 ends <t:{rnd['ends_at']}:R>. Use `/leaderboard`, `/round` and `/team` to follow along."),
            color=0x57F287))
        await self.update_scoreboard()
        return problems

    async def finish_competition(self):
        self.db.set("active", 0)
        rnd = self.db.current_round()
        if rnd:  # stopped mid-round: close it without scoring
            self.db.end_round(rnd["id"], None, 0)
        teams = self.db.teams()
        if not teams:
            return
        best = teams[0]["points"]
        champs = [t for t in teams if t["points"] == best]
        if len(champs) == 1:
            desc = f"🏆 **{champs[0]['name']}** wins {comp_name(self.db)} with **{best} points**!"
        else:
            desc = "🤝 It's a tie between " + " and ".join(f"**{t['name']}**" for t in champs) + f" on **{best} points**!"
        e = discord.Embed(title=f"🎉 {comp_name(self.db)} is over!", description=desc, color=champs[0]["color"])
        e.add_field(name="Final standings", inline=False, value="\n".join(
            f"{medal(i)} **{t['name']}** · {t['points']} pts · {fmt_xp(t['total_gained'])} XP"
            for i, t in enumerate(teams)))
        mvp = max(self.db.players(), key=lambda p: p["total_gained"], default=None)
        if mvp and mvp["total_gained"] > 0:
            e.add_field(name="MVP (most XP overall)", inline=False,
                        value=f"**{mvp['username']}** · {fmt_xp(mvp['total_gained'])} XP · {mvp['round_wins']} round wins")
        await self.announce(e)
        await self.update_scoreboard()

    async def run_forever(self):
        """Background loop: poll every POLL_MINUTES, and right when a round ends."""
        await self.bot.wait_until_ready()
        while not self.bot.is_closed():
            try:
                await self.poll()
            except Exception:
                log.exception("Poll failed")
            delay = config.POLL_MINUTES * 60
            rnd = self.db.current_round()
            if self.active and rnd:
                delay = max(5.0, min(delay, rnd["ends_at"] - time.time() + 5))
            await asyncio.sleep(delay)
