"""Settings, read from the .env file (see .env.example)."""
import os

from dotenv import load_dotenv

load_dotenv()

DISCORD_TOKEN = os.getenv("DISCORD_TOKEN", "")
# Your server's ID. With it set, slash commands appear instantly in that server.
GUILD_ID = int(os.getenv("GUILD_ID", "0") or 0)
# Optional Wynncraft API token (raises the limit from 50 to 120 requests a minute).
WYNN_API_TOKEN = os.getenv("WYNN_API_TOKEN", "") or None

DATABASE_PATH = os.getenv("DATABASE_PATH", "competition.db")

# How often the bot checks everyone's XP, in minutes. The API caches player data
# for 2 minutes, so anything under 5 is wasted.
POLL_MINUTES = float(os.getenv("POLL_MINUTES", "10"))
# Pause between player lookups, in seconds, to stay under the API rate limit.
REQUEST_DELAY = float(os.getenv("REQUEST_DELAY", "1.5"))

MAX_TEAM_SIZE = int(os.getenv("MAX_TEAM_SIZE", "5"))

# Time zone for end dates you type and for when each day's highlights roll over (midnight).
TIMEZONE = os.getenv("TIMEZONE", "America/Los_Angeles")

# Starting scoring values; change them any time in Discord with /admin scoring.
PLACEMENT_POINTS = os.getenv("PLACEMENT_POINTS", "10,8,6,5,4,3,2,1")  # 1st, 2nd, 3rd... player by XP
TEAM_XP_BONUS = os.getenv("TEAM_XP_BONUS", "10,5,3")                   # 1st, 2nd, 3rd team by total XP
MILESTONE_XP = int(os.getenv("MILESTONE_XP", "10000000"))              # 1 point per this much team XP; 0 = off

# Predictions for "today's top earner" close once this fraction of the day has passed.
PREDICTION_LOCK_FRACTION = float(os.getenv("PREDICTION_LOCK_FRACTION", "0.5"))
# Minimum minutes between overtake DMs to the same person.
ALERT_COOLDOWN_MINUTES = float(os.getenv("ALERT_COOLDOWN_MINUTES", "20"))

# --- Wynncraft sign-in (optional; see README "Account verification") ---
# The authorization URL from your Wynncraft OAuth2 application's URL generator.
WYNN_OAUTH_URL = os.getenv("WYNN_OAUTH_URL", "").strip()
# Application Secret (private apps). Leave empty for a Public Application.
WYNN_OAUTH_SECRET = os.getenv("WYNN_OAUTH_SECRET", "").strip()
# Only needed if the generated URL doesn't contain them.
WYNN_OAUTH_CLIENT_ID = os.getenv("WYNN_OAUTH_CLIENT_ID", "").strip()
WYNN_OAUTH_REDIRECT_URI = os.getenv("WYNN_OAUTH_REDIRECT_URI", "").strip()
# Automatic mode: the bot runs a small web server on this port to receive sign-ins.
# 0 = code mode (players paste a code from your callback page).
OAUTH_WEB_PORT = int(os.getenv("OAUTH_WEB_PORT", "0") or 0)
OAUTH_WEB_HOST = os.getenv("OAUTH_WEB_HOST", "0.0.0.0")
# How long a sign-in link stays valid, in minutes.
OAUTH_LINK_MINUTES = 10

# Shown on the scoreboard and announcements. Change it in Discord with /admin name.
DEFAULT_COMPETITION_NAME = os.getenv("COMPETITION_NAME", "The Ascension Cup")

MAX_LEVEL = 106
