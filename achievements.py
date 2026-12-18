"""Achievement list. Edit names, emoji or thresholds here; the bot picks them up on restart.

scope: "player" achievements belong to one player, "team" ones to the whole team.
Achievements are bragging rights only: they don't add points.
"""

ACHIEVEMENTS = {
    # --- XP grinding (checked every poll) ---
    "xp_1m":        ("📈", "Warming Up",          "Gain 1,000,000 XP during the competition", "player"),
    "xp_10m":       ("⚔️", "Grinder",              "Gain 10,000,000 XP during the competition", "player"),
    "xp_100m":      ("🔥", "No-Lifer",             "Gain 100,000,000 XP during the competition", "player"),
    "xp_1b":        ("👑", "Wynn Royalty",         "Gain 1,000,000,000 XP during the competition", "player"),
    "big_round":    ("💥", "Big Day",              "Gain 10,000,000 XP in a single round", "player"),
    "level_up":     ("⬆️", "Level Up!",            "Gain a combat level on any character", "player"),
    "max_level":    ("🏔️", "Peak Performance",     "Take a character to level 106", "player"),
    "multiclass":   ("🎭", "Jack of All Classes",  "Earn XP on 3 different characters", "player"),
    # --- Round results (checked when a round ends) ---
    "first_blood":  ("🩸", "First Blood",          "Win the competition's first round", "player"),
    "round_win":    ("🏅", "Round Winner",         "Win a round (most XP in a round)", "player"),
    "hat_trick":    ("🎩", "Hat Trick",            "Win 3 rounds", "player"),
    "legend":       ("🌟", "Legend",               "Win 10 rounds", "player"),
    "on_fire":      ("☄️", "On Fire",              "Win 3 rounds in a row", "player"),
    "photo_finish": ("📸", "Photo Finish",         "Win a round by less than 5% over second place", "player"),
    "carry":        ("🏋️", "The Carry",            "Out-earn the rest of your team combined in a round", "player"),
    "comeback":     ("🔄", "Comeback Kid",         "Win a round while your team is in last place", "player"),
    "clockwork":    ("⏰", "Clockwork",            "Earn XP in 7 rounds in a row", "player"),
    "bounty_hunter":("🎯", "Bounty Hunter",        "Claim a bounty", "player"),
    # --- Team ---
    "t_duelist":    ("⚔️", "Duel Winners",         "Win a team challenge", "team"),
    "t_on_board":   ("🥅", "On the Board",         "Score the team's first point", "team"),
    "t_full_squad": ("🤝", "Full Squad",           "Every member earns XP in the same round", "team"),
    "t_dynasty":    ("🏰", "Dynasty",              "Win 3 rounds in a row as a team", "team"),
    "t_hive_mind":  ("🐝", "Hive Mind",            "Gain 250,000,000 XP as a team", "team"),
}

XP_MILESTONES = [
    (1_000_000, "xp_1m"),
    (10_000_000, "xp_10m"),
    (100_000_000, "xp_100m"),
    (1_000_000_000, "xp_1b"),
]
BIG_ROUND_XP = 10_000_000
TEAM_XP_GOAL = 250_000_000
PHOTO_FINISH_MARGIN = 0.05
CLOCKWORK_ROUNDS = 7
MULTICLASS_CHARS = 3


def label(key: str) -> str:
    emoji, name, _, _ = ACHIEVEMENTS[key]
    return f"{emoji} {name}"
