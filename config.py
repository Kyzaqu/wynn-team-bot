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
DEFAULT_ROUND_HOURS = float(os.getenv("DEFAULT_ROUND_HOURS", "24"))
# Points the round's top XP earner wins for their team.
POINTS_PER_ROUND_WIN = int(os.getenv("POINTS_PER_ROUND_WIN", "1"))

# Predictions close once this fraction of a round has passed (0.5 = halfway).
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
