"""Achievement list. Edit names, emoji or thresholds here; the bot picks them up on restart.

scope: "player" achievements belong to one player, "team" ones to the whole team.
Achievements are bragging rights only: they don't add points.
"""

ACHIEVEMENTS = {
    # --- XP grinding (checked every few minutes) ---
    "xp_1m":         ("📈", "Warming Up",          "Gain 1,000,000 XP during the competition", "player"),
    "xp_10m":        ("⚔️", "Grinder",              "Gain 10,000,000 XP during the competition", "player"),
    "xp_100m":       ("🔥", "No-Lifer",             "Gain 100,000,000 XP during the competition", "player"),
    "xp_1b":         ("👑", "Wynn Royalty",         "Gain 1,000,000,000 XP during the competition", "player"),
    "big_day":       ("💥", "Big Day",              "Gain 10,000,000 XP in a single day", "player"),
    "level_up":      ("⬆️", "Level Up!",            "Gain a combat level on any character", "player"),
    "max_level":     ("🏔️", "Peak Performance",     "Take a character to level 106", "player"),
    "multiclass":    ("🎭", "Jack of All Classes",  "Earn XP on 3 different characters", "player"),
    # --- The race ---
    "front_runner":  ("🥇", "Front Runner",         "Hold the #1 spot on the player leaderboard", "player"),
    "climber":       ("🧗", "Climber",              "Pass 5 players on the leaderboard (in total)", "player"),
    "top_of_day":    ("☀️", "Top of the Day",       "Be the day's top XP earner", "player"),
    "daily_grind":   ("📅", "Daily Grind",          "Earn XP 5 days in a row", "player"),
    "bounty_hunter": ("🎯", "Bounty Hunter",        "Claim a bounty", "player"),
    # --- Final results ---
    "mvp":           ("🌟", "MVP",                  "Finish the competition as the #1 player", "player"),
    "podium":        ("🏅", "Podium",               "Finish in the top 3 players", "player"),
    # --- Team ---
    "t_champions":   ("🏆", "Champions",            "Win the competition", "team"),
    "t_on_board":    ("🥅", "On the Board",         "Bank the team's first points", "team"),
    "t_duelist":     ("⚔️", "Duel Winners",         "Win a team challenge", "team"),
    "t_full_squad":  ("🤝", "Full Squad",           "Every member earns XP on the same day", "team"),
    "t_hive_mind":   ("🐝", "Hive Mind",            "Gain 250,000,000 XP as a team", "team"),
}

XP_MILESTONES = [
    (1_000_000, "xp_1m"),
    (10_000_000, "xp_10m"),
    (100_000_000, "xp_100m"),
    (1_000_000_000, "xp_1b"),
]
BIG_DAY_XP = 10_000_000
TEAM_XP_GOAL = 250_000_000
MULTICLASS_CHARS = 3
CLIMBER_PASSES = 5
DAILY_GRIND_DAYS = 5


def label(key: str) -> str:
    emoji, name, _, _ = ACHIEVEMENTS[key]
    return f"{emoji} {name}"
