"""SQLite storage. Every query is tiny, so plain sqlite3 is fine inside the bot."""
import sqlite3
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS teams(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT UNIQUE COLLATE NOCASE NOT NULL,
    color INTEGER NOT NULL DEFAULT 0,
    points INTEGER NOT NULL DEFAULT 0,
    win_streak INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS players(
    uuid TEXT PRIMARY KEY,
    username TEXT NOT NULL,
    team_id INTEGER NOT NULL,
    discord_id INTEGER,
    total_gained INTEGER NOT NULL DEFAULT 0,
    round_wins INTEGER NOT NULL DEFAULT 0,
    win_streak INTEGER NOT NULL DEFAULT 0,
    active_streak INTEGER NOT NULL DEFAULT 0,
    best_round INTEGER NOT NULL DEFAULT 0,
    visible INTEGER NOT NULL DEFAULT 1,
    online INTEGER NOT NULL DEFAULT 0,
    server TEXT
);
CREATE TABLE IF NOT EXISTS char_snapshots(
    player_uuid TEXT, char_uuid TEXT, class TEXT, level INTEGER, xp INTEGER, xp_percent INTEGER,
    PRIMARY KEY(player_uuid, char_uuid)
);
CREATE TABLE IF NOT EXISTS char_gains(
    player_uuid TEXT, char_uuid TEXT, gained INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(player_uuid, char_uuid)
);
CREATE TABLE IF NOT EXISTS rounds(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    number INTEGER NOT NULL,
    started_at INTEGER NOT NULL,
    ends_at INTEGER NOT NULL,
    ended INTEGER NOT NULL DEFAULT 0,
    winner_uuid TEXT,
    winner_gain INTEGER
);
CREATE TABLE IF NOT EXISTS round_gains(
    round_id INTEGER, player_uuid TEXT, gained INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(round_id, player_uuid)
);
CREATE TABLE IF NOT EXISTS achievements(
    subject TEXT, key TEXT, earned_at INTEGER, round_number INTEGER,
    PRIMARY KEY(subject, key)
);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS point_log(
    id INTEGER PRIMARY KEY AUTOINCREMENT, team_id INTEGER, amount INTEGER, reason TEXT, ts INTEGER
);
CREATE TABLE IF NOT EXISTS bounties(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL, description TEXT, kind TEXT NOT NULL, goal INTEGER, points INTEGER NOT NULL,
    created_at INTEGER NOT NULL, ends_at INTEGER, status TEXT NOT NULL DEFAULT 'active',
    winner_uuid TEXT, winner_team_id INTEGER
);
CREATE TABLE IF NOT EXISTS bounty_baselines(bounty_id INTEGER, player_uuid TEXT, base INTEGER,
    PRIMARY KEY(bounty_id, player_uuid));
CREATE TABLE IF NOT EXISTS challenges(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT, team_a INTEGER NOT NULL, team_b INTEGER NOT NULL, points INTEGER NOT NULL,
    created_at INTEGER NOT NULL, ends_at INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'active',
    winner_team_id INTEGER, a_gain INTEGER, b_gain INTEGER
);
CREATE TABLE IF NOT EXISTS challenge_baselines(challenge_id INTEGER, player_uuid TEXT, base INTEGER,
    PRIMARY KEY(challenge_id, player_uuid));
CREATE TABLE IF NOT EXISTS predictions(round_id INTEGER, discord_id INTEGER, player_uuid TEXT, made_at INTEGER,
    PRIMARY KEY(round_id, discord_id));
CREATE TABLE IF NOT EXISTS predictor_scores(discord_id INTEGER PRIMARY KEY, correct INTEGER NOT NULL DEFAULT 0,
    total INTEGER NOT NULL DEFAULT 0, streak INTEGER NOT NULL DEFAULT 0, best_streak INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS alert_subs(discord_id INTEGER PRIMARY KEY);
CREATE TABLE IF NOT EXISTS history(ts INTEGER, kind TEXT, ref TEXT, points INTEGER, xp INTEGER);
CREATE INDEX IF NOT EXISTS history_idx ON history(kind, ref, ts);
"""

# Columns added after the first version; applied to older databases on startup.
MIGRATIONS = [("teams", "role_id", "INTEGER"), ("players", "verified", "INTEGER NOT NULL DEFAULT 0"),
              ("teams", "milestones", "INTEGER NOT NULL DEFAULT 0"), ("players", "passes", "INTEGER NOT NULL DEFAULT 0"),
              ("teams", "text_channel_id", "INTEGER"), ("teams", "voice_channel_id", "INTEGER"),
              ("teams", "channels_owned", "INTEGER NOT NULL DEFAULT 0")]


class DB:
    def __init__(self, path: str):
        self.conn = sqlite3.connect(path)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        for table, col, typ in MIGRATIONS:
            cols = [r[1] for r in self.conn.execute(f"PRAGMA table_info({table})")]
            if col not in cols:
                self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {typ}")
        self.conn.commit()

    # --- helpers ---
    def q(self, sql, args=()):
        return [dict(r) for r in self.conn.execute(sql, args).fetchall()]

    def one(self, sql, args=()):
        r = self.conn.execute(sql, args).fetchone()
        return dict(r) if r else None

    def x(self, sql, args=()):
        cur = self.conn.execute(sql, args)
        self.conn.commit()
        return cur

    # --- settings ---
    def get(self, key, default=None):
        r = self.one("SELECT value FROM settings WHERE key=?", (key,))
        return r["value"] if r else default

    def set(self, key, value):
        self.x("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
               (key, None if value is None else str(value)))

    # --- teams ---
    def teams(self):
        """All teams, ranked: points, then total XP gained."""
        return self.q("""
            SELECT t.*, COUNT(p.uuid) AS size, COALESCE(SUM(p.total_gained),0) AS total_gained
            FROM teams t LEFT JOIN players p ON p.team_id=t.id
            GROUP BY t.id ORDER BY t.points DESC, total_gained DESC, t.name""")

    def team(self, team_id):
        return next((t for t in self.teams() if t["id"] == team_id), None)

    def team_by_name(self, name):
        return next((t for t in self.teams() if t["name"].lower() == name.strip().lower()), None)

    def create_team(self, name, color):
        self.x("INSERT INTO teams(name,color) VALUES(?,?)", (name.strip(), color))

    def delete_team(self, team_id):
        for p in self.players(team_id):
            self.remove_player(p["uuid"])
        self.x("DELETE FROM achievements WHERE subject=?", (f"t:{team_id}",))
        self.x("UPDATE challenges SET status='cancelled' WHERE status='active' AND (team_a=? OR team_b=?)",
               (team_id, team_id))
        self.x("DELETE FROM teams WHERE id=?", (team_id,))

    def add_team_points(self, team_id, amount, reason=""):
        self.x("UPDATE teams SET points=points+? WHERE id=?", (amount, team_id))
        self.x("INSERT INTO point_log(team_id,amount,reason,ts) VALUES(?,?,?,?)",
               (team_id, amount, reason, int(time.time())))

    def set_team_channels(self, team_id, text_id, voice_id, owned):
        self.x("UPDATE teams SET text_channel_id=?, voice_channel_id=?, channels_owned=? WHERE id=?",
               (text_id, voice_id, int(owned), team_id))

    def set_team_role(self, team_id, role_id):
        self.x("UPDATE teams SET role_id=? WHERE id=?", (role_id, team_id))

    def set_team_milestones(self, team_id, value):
        self.x("UPDATE teams SET milestones=? WHERE id=?", (value, team_id))

    def set_team_streak(self, team_id, value):
        self.x("UPDATE teams SET win_streak=? WHERE id=?", (value, team_id))

    # --- players ---
    def players(self, team_id=None):
        if team_id is None:
            return self.q("SELECT * FROM players ORDER BY username COLLATE NOCASE")
        return self.q("SELECT * FROM players WHERE team_id=? ORDER BY total_gained DESC", (team_id,))

    def player(self, uuid):
        return self.one("SELECT * FROM players WHERE uuid=?", (uuid,))

    def player_by_name(self, name):
        return self.one("SELECT * FROM players WHERE username=? COLLATE NOCASE", (name.strip(),))

    def player_by_discord(self, discord_id):
        return self.one("SELECT * FROM players WHERE discord_id=?", (discord_id,))

    def add_player(self, uuid, username, team_id, discord_id=None):
        self.x("INSERT INTO players(uuid,username,team_id,discord_id) VALUES(?,?,?,?)",
               (uuid, username, team_id, discord_id))

    def set_discord(self, uuid, discord_id, verified=None):
        self.x("UPDATE players SET discord_id=? WHERE uuid=?", (discord_id, uuid))
        if verified is not None:
            self.x("UPDATE players SET verified=? WHERE uuid=?", (int(verified), uuid))

    def move_player(self, uuid, team_id):
        self.x("UPDATE players SET team_id=? WHERE uuid=?", (team_id, uuid))

    def remove_player(self, uuid):
        for table, col in (("char_snapshots", "player_uuid"), ("char_gains", "player_uuid"),
                           ("players", "uuid")):
            self.x(f"DELETE FROM {table} WHERE {col}=?", (uuid,))
        self.x("DELETE FROM achievements WHERE subject=?", (f"p:{uuid}",))

    def update_player(self, uuid, **fields):
        if not fields:
            return
        cols = ", ".join(f"{k}=?" for k in fields)
        self.x(f"UPDATE players SET {cols} WHERE uuid=?", (*fields.values(), uuid))

    # --- character snapshots ---
    def snapshots(self, uuid):
        return {r["char_uuid"]: r for r in self.q("SELECT * FROM char_snapshots WHERE player_uuid=?", (uuid,))}

    def save_snapshot(self, uuid, char_uuid, ch):
        self.x("""INSERT INTO char_snapshots(player_uuid,char_uuid,class,level,xp,xp_percent) VALUES(?,?,?,?,?,?)
                  ON CONFLICT(player_uuid,char_uuid) DO UPDATE SET
                  class=excluded.class, level=excluded.level, xp=excluded.xp, xp_percent=excluded.xp_percent""",
               (uuid, char_uuid, ch["class"], ch["level"], ch["xp"], ch["xp_percent"]))

    # --- XP gains ---
    def add_gain(self, round_id, uuid, char_uuid, amount):
        if amount <= 0:
            return
        self.x("""INSERT INTO round_gains(round_id,player_uuid,gained) VALUES(?,?,?)
                  ON CONFLICT(round_id,player_uuid) DO UPDATE SET gained=gained+excluded.gained""",
               (round_id, uuid, amount))
        self.x("""INSERT INTO char_gains(player_uuid,char_uuid,gained) VALUES(?,?,?)
                  ON CONFLICT(player_uuid,char_uuid) DO UPDATE SET gained=gained+excluded.gained""",
               (uuid, char_uuid, amount))
        self.x("UPDATE players SET total_gained=total_gained+? WHERE uuid=?", (amount, uuid))

    def round_gains(self, round_id):
        """Every player with their XP for the round (0 if none), highest first."""
        return self.q("""
            SELECT p.uuid, p.username, p.team_id, COALESCE(g.gained,0) AS gained
            FROM players p LEFT JOIN round_gains g ON g.player_uuid=p.uuid AND g.round_id=?
            ORDER BY gained DESC, p.username COLLATE NOCASE""", (round_id,))

    def player_round_gain(self, round_id, uuid):
        r = self.one("SELECT gained FROM round_gains WHERE round_id=? AND player_uuid=?", (round_id, uuid))
        return r["gained"] if r else 0

    def chars_with_gain(self, uuid):
        return self.one("SELECT COUNT(*) AS n FROM char_gains WHERE player_uuid=? AND gained>0", (uuid,))["n"]

    # --- rounds ---
    def current_round(self):
        return self.one("SELECT * FROM rounds WHERE ended=0 ORDER BY id DESC LIMIT 1")

    def start_round(self, number, started_at, ends_at):
        self.x("INSERT INTO rounds(number,started_at,ends_at) VALUES(?,?,?)", (number, int(started_at), int(ends_at)))
        return self.current_round()

    def end_round(self, round_id, winner_uuid, winner_gain):
        self.x("UPDATE rounds SET ended=1, winner_uuid=?, winner_gain=? WHERE id=?",
               (winner_uuid, winner_gain, round_id))

    def past_rounds(self, limit=10):
        return self.q("""SELECT r.*, p.username AS winner_name, t.name AS team_name
                         FROM rounds r LEFT JOIN players p ON p.uuid=r.winner_uuid
                         LEFT JOIN teams t ON t.id=p.team_id
                         WHERE r.ended=1 ORDER BY r.id DESC LIMIT ?""", (limit,))

    # --- achievements ---
    def grant(self, subject, key, round_number=None) -> bool:
        cur = self.x("INSERT OR IGNORE INTO achievements(subject,key,earned_at,round_number) VALUES(?,?,?,?)",
                     (subject, key, int(time.time()), round_number))
        return cur.rowcount == 1

    def achievements_of(self, subject):
        return self.q("SELECT * FROM achievements WHERE subject=? ORDER BY earned_at", (subject,))

    def achievement_holders(self, key):
        return self.q("SELECT * FROM achievements WHERE key=? ORDER BY earned_at", (key,))

    # --- bounties ---
    def create_bounty(self, title, description, kind, goal, points, ends_at):
        cur = self.x("""INSERT INTO bounties(title,description,kind,goal,points,created_at,ends_at)
                        VALUES(?,?,?,?,?,?,?)""",
                     (title, description, kind, goal, points, int(time.time()), ends_at))
        bid = cur.lastrowid
        for p in self.players():
            self.x("INSERT INTO bounty_baselines VALUES(?,?,?)", (bid, p["uuid"], p["total_gained"]))
        return bid

    def bounty(self, bounty_id):
        return self.one("SELECT * FROM bounties WHERE id=?", (bounty_id,))

    def active_bounties(self):
        return self.q("SELECT * FROM bounties WHERE status='active' ORDER BY id")

    def recent_bounties(self, limit=5):
        return self.q("SELECT * FROM bounties WHERE status!='active' ORDER BY id DESC LIMIT ?", (limit,))

    def bounty_progress(self, bounty_id):
        """XP each player has gained since the bounty was posted, highest first.
        Players who joined later have no baseline: all their tracked XP came after."""
        return self.q("""SELECT p.uuid, p.username, p.team_id, p.total_gained - COALESCE(b.base,0) AS gain
                         FROM players p LEFT JOIN bounty_baselines b ON b.player_uuid=p.uuid AND b.bounty_id=?
                         ORDER BY gain DESC""", (bounty_id,))

    def finish_bounty(self, bounty_id, status, winner_uuid=None, team_id=None):
        self.x("UPDATE bounties SET status=?, winner_uuid=?, winner_team_id=? WHERE id=?",
               (status, winner_uuid, team_id, bounty_id))

    # --- challenges (team vs team) ---
    def create_challenge(self, title, team_a, team_b, points, ends_at):
        cur = self.x("""INSERT INTO challenges(title,team_a,team_b,points,created_at,ends_at)
                        VALUES(?,?,?,?,?,?)""", (title, team_a, team_b, points, int(time.time()), ends_at))
        cid = cur.lastrowid
        for p in self.players():
            self.x("INSERT INTO challenge_baselines VALUES(?,?,?)", (cid, p["uuid"], p["total_gained"]))
        return cid

    def challenge(self, cid):
        return self.one("SELECT * FROM challenges WHERE id=?", (cid,))

    def active_challenges(self):
        return self.q("SELECT * FROM challenges WHERE status='active' ORDER BY ends_at")

    def challenge_progress(self, cid):
        """{team_id: XP gained since the challenge started} for both teams."""
        c = self.challenge(cid)
        rows = self.q("""SELECT p.team_id, SUM(p.total_gained - COALESCE(b.base,0)) AS gain
                         FROM players p LEFT JOIN challenge_baselines b ON b.player_uuid=p.uuid AND b.challenge_id=?
                         WHERE p.team_id IN (?,?) GROUP BY p.team_id""", (cid, c["team_a"], c["team_b"]))
        out = {c["team_a"]: 0, c["team_b"]: 0}
        out.update({r["team_id"]: r["gain"] or 0 for r in rows})
        return out

    def finish_challenge(self, cid, status, winner_team_id=None, a_gain=0, b_gain=0):
        self.x("UPDATE challenges SET status=?, winner_team_id=?, a_gain=?, b_gain=? WHERE id=?",
               (status, winner_team_id, a_gain, b_gain, cid))

    # --- predictions ---
    def set_prediction(self, round_id, discord_id, uuid):
        self.x("""INSERT INTO predictions VALUES(?,?,?,?) ON CONFLICT(round_id,discord_id)
                  DO UPDATE SET player_uuid=excluded.player_uuid, made_at=excluded.made_at""",
               (round_id, discord_id, uuid, int(time.time())))

    def prediction(self, round_id, discord_id):
        return self.one("SELECT * FROM predictions WHERE round_id=? AND discord_id=?", (round_id, discord_id))

    def predictions_for_round(self, round_id):
        return self.q("SELECT * FROM predictions WHERE round_id=?", (round_id,))

    def record_prediction_result(self, discord_id, correct):
        self.x("INSERT OR IGNORE INTO predictor_scores(discord_id) VALUES(?)", (discord_id,))
        if correct:
            self.x("""UPDATE predictor_scores SET correct=correct+1, total=total+1, streak=streak+1,
                      best_streak=MAX(best_streak, streak+1) WHERE discord_id=?""", (discord_id,))
        else:
            self.x("UPDATE predictor_scores SET total=total+1, streak=0 WHERE discord_id=?", (discord_id,))

    def predictor_leaderboard(self, limit=10):
        return self.q("SELECT * FROM predictor_scores ORDER BY correct DESC, total ASC LIMIT ?", (limit,))

    def predictor(self, discord_id):
        return self.one("SELECT * FROM predictor_scores WHERE discord_id=?", (discord_id,))

    # --- overtake alert subscriptions ---
    def toggle_alerts(self, discord_id) -> bool:
        if self.one("SELECT 1 AS x FROM alert_subs WHERE discord_id=?", (discord_id,)):
            self.x("DELETE FROM alert_subs WHERE discord_id=?", (discord_id,))
            return False
        self.x("INSERT INTO alert_subs VALUES(?)", (discord_id,))
        return True

    def alert_subs(self):
        return {r["discord_id"] for r in self.q("SELECT discord_id FROM alert_subs")}

    # --- history for charts ---
    def record_history(self, ts=None):
        ts = int(ts or time.time())
        for t in self.teams():
            self.conn.execute("INSERT INTO history VALUES(?,?,?,?,?)", (ts, "t", str(t["id"]), t["points"], t["total_gained"]))
        for p in self.players():
            self.conn.execute("INSERT INTO history VALUES(?,?,?,?,?)", (ts, "p", p["uuid"], 0, p["total_gained"]))
        self.conn.commit()

    def history(self, kind, ref):
        return self.q("SELECT ts, points, xp FROM history WHERE kind=? AND ref=? ORDER BY ts", (kind, str(ref)))

    def team_xp_per_round(self):
        """[(round_number, {team_id: xp})] for every round so far."""
        rows = self.q("""SELECT r.number, p.team_id, SUM(g.gained) AS xp FROM rounds r
                         JOIN round_gains g ON g.round_id=r.id JOIN players p ON p.uuid=g.player_uuid
                         GROUP BY r.number, p.team_id ORDER BY r.number""")
        out = {}
        for r in rows:
            out.setdefault(r["number"], {})[r["team_id"]] = r["xp"]
        numbers = [r["number"] for r in self.q("SELECT number FROM rounds ORDER BY number")]
        return [(n, out.get(n, {})) for n in numbers]

    # --- reset for a new competition ---
    def reset_competition(self):
        for table in ("rounds", "round_gains", "char_gains", "achievements", "char_snapshots", "point_log",
                      "predictions", "predictor_scores", "history", "bounty_baselines", "challenge_baselines"):
            self.x(f"DELETE FROM {table}")
        self.x("UPDATE players SET total_gained=0, round_wins=0, win_streak=0, active_streak=0, best_round=0, passes=0")
        self.x("UPDATE teams SET points=0, win_streak=0, milestones=0")
        self.set("final_scored", 0)
        self.x("UPDATE bounties SET status='cancelled' WHERE status='active'")
        self.x("UPDATE challenges SET status='cancelled' WHERE status='active'")
