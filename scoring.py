"""How teams score, and the competition's clock.

A team's score has four parts:
  earned     points already banked: milestones, bounties, challenges, manual corrections
  placement  every player is ranked by XP gained; places earn points for their team
  bonus      the teams with the most total XP get bonus points
While the competition runs, placement and bonus are *projected* from the current standings.
When it ends they are awarded for real and added to earned.
"""
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import config


# ---------- settings ----------
def _int_list(text, default):
    try:
        values = [int(x) for x in str(text).replace(" ", "").split(",") if x != ""]
        return [v for v in values if v >= 0] or default
    except ValueError:
        return default


def settings(db) -> dict:
    return {
        "placement": _int_list(db.get("placement_points", config.PLACEMENT_POINTS), [10, 8, 6, 5, 4, 3, 2, 1]),
        "team_bonus": _int_list(db.get("team_xp_bonus", config.TEAM_XP_BONUS), [10, 5, 3]),
        "milestone_xp": int(db.get("milestone_xp", config.MILESTONE_XP) or 0),
    }


def describe(db) -> str:
    s = settings(db)
    from utils import fmt_xp
    place = ", ".join(f"{i + 1}. {p}" for i, p in enumerate(s["placement"]))
    bonus = ", ".join(f"{i + 1}. {p}" for i, p in enumerate(s["team_bonus"]))
    milestone = f"1 point per {fmt_xp(s['milestone_xp'])} XP a team gains" if s["milestone_xp"] else "off"
    return (f"**Player placings** (points by place, at the end): {place}\n"
            f"**Team XP bonus** (teams with the most XP, at the end): {bonus}\n"
            f"**Milestones** (live): {milestone}\n"
            f"**Bounties & challenges** (live): points set by the admins")


# ---------- standings ----------
def _ranks(values):
    """Competition ranking: equal values share a place (1, 1, 3...). values sorted high to low."""
    ranks, prev, rank = [], None, 0
    for i, v in enumerate(values):
        if v != prev:
            rank, prev = i, v
        ranks.append(rank)
    return ranks


def player_ranking(db):
    """Players who've gained XP, best first, with their 0-based place and placement points."""
    s = settings(db)
    players = sorted((p for p in db.players() if p["total_gained"] > 0), key=lambda p: -p["total_gained"])
    out = []
    for p, r in zip(players, _ranks([p["total_gained"] for p in players])):
        out.append({**p, "place": r, "place_points": s["placement"][r] if r < len(s["placement"]) else 0})
    return out


def standings(db):
    """Teams with earned, projected placement/bonus and total points, best first."""
    s = settings(db)
    teams = db.teams()
    placement = {t["id"]: 0 for t in teams}
    for p in player_ranking(db):
        placement[p["team_id"]] = placement.get(p["team_id"], 0) + p["place_points"]
    by_xp = sorted((t for t in teams if t["total_gained"] > 0), key=lambda t: -t["total_gained"])
    bonus = {t["id"]: 0 for t in teams}
    for t, r in zip(by_xp, _ranks([t["total_gained"] for t in by_xp])):
        bonus[t["id"]] = s["team_bonus"][r] if r < len(s["team_bonus"]) else 0
    final = db.get("final_scored") == "1"  # after the end, placement/bonus are already in points
    out = []
    for t in teams:
        pl, bo = (0, 0) if final else (placement[t["id"]], bonus[t["id"]])
        out.append({**t, "earned": t["points"], "placement": pl, "bonus": bo, "score": t["points"] + pl + bo})
    out.sort(key=lambda t: (-t["score"], -t["total_gained"], t["name"].lower()))
    return out


def team_standing(db, team_id):
    return next((t for t in standings(db) if t["id"] == team_id), None)


# ---------- clock ----------
def tz():
    try:
        return ZoneInfo(config.TIMEZONE)
    except Exception:
        return ZoneInfo("UTC")


def ends_at(db) -> int | None:
    v = db.get("ends_at")
    return int(v) if v else None


def day_end(start_ts: float, comp_end: float) -> int:
    """A day runs to the next local midnight, or the competition's end if that's sooner."""
    local = datetime.fromtimestamp(start_ts, tz())
    midnight = (local + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return int(min(midnight.timestamp(), comp_end))


END_FORMATS = ["%Y-%m-%d %H:%M", "%Y-%m-%d", "%m/%d/%Y %H:%M", "%m/%d/%Y", "%m/%d %H:%M", "%m/%d"]


def parse_end(text: str) -> int:
    """'2027-01-15 20:00', '2027-01-15', '1/15/2027 8:00 PM'-style input, in config.TIMEZONE."""
    text = " ".join(text.strip().upper().replace(".", "").split())
    pm = text.endswith("PM")
    am = text.endswith("AM")
    if pm or am:
        text = text[:-2].strip()
    now = datetime.now(tz())
    for fmt in END_FORMATS:
        try:
            dt = datetime.strptime(text, fmt)
        except ValueError:
            continue
        if "%Y" not in fmt:
            dt = dt.replace(year=now.year)
            if dt.replace(tzinfo=tz()) < now:
                dt = dt.replace(year=now.year + 1)
        if "%H" not in fmt:
            dt = dt.replace(hour=23, minute=59)
        if pm and dt.hour < 12:
            dt = dt.replace(hour=dt.hour + 12)
        if am and dt.hour == 12:
            dt = dt.replace(hour=0)
        return int(dt.replace(tzinfo=tz()).timestamp())
    raise ValueError("Use a date like `2027-01-15 20:00`, `2027-01-15` or `1/15 8:00 PM` "
                     f"(times are {config.TIMEZONE}).")


def resolve_end(days=None, hours=None, end=None) -> int:
    """Turn the admin's choice into a timestamp. Raises ValueError with a friendly message."""
    if end:
        ts = parse_end(end)
    elif days or hours:
        ts = int(time.time() + (days or 0) * 86400 + (hours or 0) * 3600)
    else:
        raise ValueError("Give a length (`days` and/or `hours`) or an exact `end` date.")
    if ts < time.time() + 600:
        raise ValueError("The end needs to be at least 10 minutes from now.")
    return ts
