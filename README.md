# Emerald Ledger

A Discord bot for Wynncraft team XP competitions.

Teams of up to 5 race to earn Wynncraft combat XP over one stretch of time that you set (a length, like
7 days, or an exact end date). Teams score points from player placings, a team XP bonus, XP milestones,
and bounties and challenges you post. The team with the most points at the end wins.

Everything can be done with buttons: a live scoreboard with a button panel stays pinned in your channel.

## Setup

1. **Create the bot.** Go to https://discord.com/developers/applications → *New Application* → *Bot* →
   *Reset Token* and copy the token.
2. **Invite it.** *OAuth2 → URL Generator*: tick `bot` and `applications.commands`, then the permissions
   **View Channels, Send Messages, Embed Links, Attach Files, Manage Messages** (to pin the scoreboard),
   **Manage Roles** (for team roles) and **Manage Channels** (for private team channels). Open the generated link and pick your server.
3. **Role order.** In *Server Settings → Roles*, drag the bot's role **above** where team roles will go.
   Discord only lets a bot hand out roles below its own.
4. **Install.** Requires Python 3.10+.
   ```
   pip install -r requirements.txt
   ```
5. **Configure.** Copy `.env.example` to `.env`, paste the token, and set `GUILD_ID` to your server's ID
   (turn on Developer Mode in Discord, then right-click the server → *Copy Server ID*). With `GUILD_ID` set,
   commands appear instantly.
6. **Run.** `python bot.py`. Keep it running on a PC, VPS or bot host; everything is saved in `competition.db`.

## Running a competition

Admin commands need the Manage Server permission.

```
/admin channel #competition-feed            results, lead changes, bounties, achievements
/admin team-create name:Red color:#e74c3c   also makes a "Red" role, #red and "Red VC" (private)
/admin team-create name:Blue color:#3498db
/admin scoreboard #competition              live scoreboard + button panel, pinned
```

Players then join themselves with the **Join a team** button or `/join`. They pick a team, sign in with
Wynncraft (or type their Minecraft name if sign-in is off), and get the team role. **Each person can only join one team**, and they can't switch
by themselves. You can still move them with `/admin player-move`.

```
/admin check                                confirm every player's XP is visible
/admin joining open:False                   (optional) lock the rosters
/admin start days:7                         resets scores and starts the clock
```

Set the end however you like:

```
/admin start days:7                         lasts 7 days
/admin start days:2 hours:12                lasts 2½ days
/admin start end:2027-01-15 20:00           ends at an exact time (also: 1/15 8:00 PM)
/admin end-time end:2027-01-20 20:00        move the end while it's running (or days:/hours: from now)
/admin stop confirm:True                    end early; final points are awarded right away
```

End dates use the `TIMEZONE` in `.env` (default `America/Los_Angeles`).

### Team channels

`/admin team-create` also makes a private text channel and voice channel for the team, inside a **Teams**
category (created if it doesn't exist). Only that team's role (plus admins and the bot) can see them, and
the bot posts a welcome there whenever someone joins.

- Skip it for a team with `channels:False`.
- Already made channels by hand? Link them: `/admin team-channels team:Red text:#red-chat voice:Red VC`.
  They're made private to the team (turn that off with `make_private:False`).
- `/admin team-delete` deletes channels the bot created, but never channels you linked.
- After `/admin team-role`, the channels follow the new role.

### Scoring

A team's score adds up four things:

| Part | When | Default |
|---|---|---|
| **Player placings** | At the end, every player is ranked by XP gained; each place earns points for their team | 1st 10, 2nd 8, 3rd 6, 4th 5, 5th 4, 6th 3, 7th 2, 8th 1 |
| **Team XP bonus** | At the end, the teams with the most total XP get a bonus | 1st 10, 2nd 5, 3rd 3 |
| **Milestones** | Live: every time a team's total XP passes another step | 1 point per 10M XP |
| **Bounties & challenges** | Live: whatever points you set | — |

While the competition runs, the leaderboard shows **projected** points: banked points plus what the current
placings and XP bonus would give if it ended now. At the end those become real. Ties for the win go to the
team with more total XP. Players tied on XP share a place.

Change any of it with `/admin scoring`, for example:

```
/admin scoring                                        show the current values
/admin scoring placement:15,10,7,5,3,2,1              points by player place
/admin scoring team_xp_bonus:20,10,5                  bonus for the top XP teams
/admin scoring milestone_xp:25000000                  1 point per 25M team XP (0 turns milestones off)
```

Changing the milestone size mid-competition doesn't take back points already paid out.

### Daily highlights

Every day at midnight the feed gets a **☀️ Day highlights** post: the day's top earner, the top 5,
each team's XP that day, and the overall standings. They're bragging rights only, with no points.

### All admin commands

| Command | What it does |
|---|---|
| `/admin team-create` / `team-delete` | Create or delete a team (and its role) |
| `/admin team-role` | Use an existing role for a team, or recreate a deleted one |
| `/admin team-channels` | Create a team's missing channels, or link channels you already made |
| `/admin player-add` / `player-remove` / `player-move` | Manage rosters by hand |
| `/admin name` | Rename the competition (default: The Ascension Cup) |
| `/admin joining` | Open or close self-joining |
| `/admin verification` | Require (or stop requiring) Wynncraft sign-in to join |
| `/admin channel` | Where announcements go |
| `/admin scoreboard` | Post the live scoreboard in a channel |
| `/admin start` | Start the competition (resets scores), with a length or an end date |
| `/admin end-time` | Change when it ends |
| `/admin stop` | End it now and award final points |
| `/admin scoring` | See or change how points are awarded |
| `/admin refresh` | Check everyone's XP right now |
| `/admin check` | Find players whose XP is hidden |
| `/admin points` | Manual point corrections |
| `/admin bounty-create` / `bounty-award` / `bounty-cancel` | Bounties (below) |
| `/admin challenge-create` / `challenge-cancel` | Team challenges (below) |

### Bounties

You choose the points (1–1000) for each one. There are three kinds:

- **First to gain an XP goal**: the first player to gain `xp_goal` XP after you post it wins. Optional time limit.
- **Most XP before a deadline**: whoever gains the most XP in the next `hours` wins.
- **Manual (I pick the winner)**: anything the API can't track, like "first to clear a raid, post a screenshot".
  Give it to the winner with `/admin bounty-award`.

The winner's team gets the points, and the winner unlocks 🎯 Bounty Hunter.

```
/admin bounty-create title:Weekend sprint kind:First to gain an XP goal points:3 xp_goal:20000000
/admin bounty-create title:Night owl kind:Most XP before a deadline points:2 hours:8
/admin bounty-create title:Raid clear kind:Manual points:5 description:Clear NOTG and post a screenshot
```

### Team challenges

`/admin challenge-create team_a:Red team_b:Blue hours:12 points:4` pits two teams against each other.
Whichever team gains more XP in that window wins the points (a draw gives none). Both team roles get pinged.

## For players

The scoreboard panel's buttons (or `/menu`) give private answers that only you can see:

| Button | Command | What it does |
|---|---|---|
| 🏆 Leaderboard | `/leaderboard` | Team standings with projected points |
| 👤 Players | `/players`, `/today` | Every player ranked by XP, plus today's top earners |
| 👥 Teams | `/team`, `/teams` | Flip through any team with ◀ ▶ or a dropdown |
| 🙋 My stats | `/player` | Your stats, characters and achievements |
| 🏅 Achievements | `/achievements` | Your progress on every achievement |
| 🎯 Bounties | `/bounties` | Open bounties, challenges and who's closest |
| 🔮 Predict | `/predict`, `/predictions` | Guess today's top earner |
| 📈 Charts | `/chart` | Progress charts |
| 🔔 Alerts | `/alerts` | DMs when someone overtakes you |
| ➕ Join a team | `/join` | Sign up (one team only) |
| | `/verify` | Prove your Minecraft account is yours (🔐) |

Also: `/compare` (two teams head to head), `/history` (past days' top earners), `/rules`.

**Predictions:** guess who will be **today's top earner**. You can change your pick until predictions close
halfway through the day. Correct picks climb the `/predictions` leaderboard, which is separate from team points.

**Overtake alerts:** the feed channel announces a new #1 player (and pings whoever lost the spot) and a new
leading team (pinging its role), with a 🚨 in the final hour. With 🔔 Alerts on, you also get a DM when
someone passes you on the player leaderboard, at most once every 20 minutes.

**Charts:** team points over time (projected), team XP over time, XP per day by team, and each team's players.

## Account verification (Wynncraft sign-in)

Optional, but recommended. Without it, anyone could type someone else's Minecraft name and claim
their XP. With it, joining means signing in with Wynncraft, and the bot only accepts the Minecraft
account Wynncraft says belongs to that person.

- Joining asks players to **Sign in with Wynncraft** instead of typing a name. They're marked 🔐.
- Players already on a team (for example, added by an admin) can run `/verify`.
- If someone claimed an account that isn't theirs, the real owner just verifies: the spot, the team
  role and the account pass to them, and the feed channel announces the correction.
- An account that's already verified can't be taken by anyone else.
- The bot only asks for the `identify` permission. It uses the sign-in once to read which Minecraft
  account is yours, then throws the access token away. Nothing else about your account is stored.
- `/admin player-add` still works without sign-in (admins are trusted); those players show as not verified.

There are two ways to run it. **Code mode** works anywhere, including a home PC. **Automatic mode**
skips the copy-paste but needs the bot reachable from the internet over https.

### Code mode (recommended)

After approving on Wynncraft, players land on a small page in this repository (`docs/callback.html`,
hosted free on GitHub Pages) that shows a code. They copy it and paste it into Discord. The code is
useless to anyone else: only your bot holds the secret that redeems it.

1. **Publish the callback page.** On GitHub (the repository must be public for free GitHub Pages):
   *Settings → Pages → Build and deployment → Source: Deploy from a branch*, branch `main`, folder
   `/docs`, then *Save*. After a minute your page is live at
   `https://YOUR-USERNAME.github.io/YOUR-REPO/callback.html`. Open it once to check: it should say
   "Sign-in didn't finish" (that's expected without a code).
2. **Create the Wynncraft application.** On wynncraft.com: *Account dashboard → My Applications →
   Add application*.
   - Name: `Emerald Ledger`. Add a short description.
   - Redirect URL: the callback page address from step 1, exactly.
   - Scopes: tick **identify** only.
   - **Public Application: off.** Copy the **Application Secret** before leaving the page; it's hidden afterwards.
3. **Copy the generated URL.** In the application's URL generator, pick your redirect URL and copy the
   generated authorization URL.
4. **Add both to `.env`** and restart the bot:
   ```
   WYNN_OAUTH_URL=paste-the-generated-url
   WYNN_OAUTH_SECRET=paste-the-application-secret
   ```

Sign-in is now required for joining. Turn it off or on with `/admin verification`. Ask existing
players to run `/verify`; `/admin check` shows who has.

If the generated URL doesn't include the application ID or redirect URL, add them yourself:
`WYNN_OAUTH_CLIENT_ID=...` and `WYNN_OAUTH_REDIRECT_URI=...`.

**Public Application instead?** Also works: turn it on and leave `WYNN_OAUTH_SECRET` empty. The bot
always uses PKCE, which Wynncraft requires for public apps. A private app with a secret is slightly stronger.

### Automatic mode (bot on a server)

The bot runs its own little web page and links players the moment they approve, with no code to copy.
You need an https address that reaches the bot, for example a VPS with a domain and a reverse proxy
such as Caddy (`caddy reverse-proxy --from gk.yourdomain.com --to localhost:8080`), or a Cloudflare
Tunnel to your domain.

1. Create the Wynncraft application as above, with a redirect URL like `https://gk.yourdomain.com/wynn/callback`.
2. In `.env`, set `WYNN_OAUTH_URL`, `WYNN_OAUTH_SECRET` and `OAUTH_WEB_PORT=8080` (the port your proxy forwards to).
3. Restart. Visiting `https://gk.yourdomain.com/` should say "Emerald Ledger is running."

## Achievements

Edit `achievements.py` to rename them or change thresholds. The XP targets are guesses; tune them to how fast your players level.

| | Name | How to unlock |
|---|---|---|
| 📈 | Warming Up | Gain 1M XP |
| ⚔️ | Grinder | Gain 10M XP |
| 🔥 | No-Lifer | Gain 100M XP |
| 👑 | Wynn Royalty | Gain 1B XP |
| 💥 | Big Day | 10M XP in a single day |
| ⬆️ | Level Up! | Gain a combat level |
| 🏔️ | Peak Performance | Reach level 106 |
| 🎭 | Jack of All Classes | Earn XP on 3 characters |
| 🥇 | Front Runner | Hold the #1 player spot |
| 🧗 | Climber | Pass 5 players on the leaderboard (in total) |
| ☀️ | Top of the Day | Be a day's top earner |
| 📅 | Daily Grind | Earn XP 5 days in a row |
| 🎯 | Bounty Hunter | Claim a bounty |
| 🌟 | MVP | Finish as the #1 player |
| 🏅 | Podium | Finish in the top 3 players |
| 🏆 | Champions (team) | Win the competition |
| 🥅 | On the Board (team) | Bank the team's first points |
| ⚔️ | Duel Winners (team) | Win a team challenge |
| 🤝 | Full Squad (team) | Every member earns XP on the same day |
| 🐝 | Hive Mind (team) | Gain 250M XP as a team |

## How XP is counted

- When the competition starts, or when someone joins later, the bot records each character's level and XP as their starting line.
- Every 10 minutes it checks again and adds the difference. Combat XP counts across all characters; profession XP doesn't.
- A character created during the competition counts from zero.
- If the bot is offline, nothing is lost: the next check adds everything gained since the last one. If it's
  offline when the competition ends, it takes a final reading and scores as soon as it's back, so XP gained
  after the end time can still sneak in. Keep it running (or on a host) near the end.
- Wynncraft players can hide their character data. The bot can't count hidden XP, and it warns them when they join.
- Turn on **Account verification** (above) so nobody can claim a Minecraft account that isn't theirs.

## Settings (.env)

| Setting | Default | Meaning |
|---|---|---|
| `COMPETITION_NAME` | The Ascension Cup | Starting name (`/admin name` overrides it) |
| `POLL_MINUTES` | 10 | How often XP is checked |
| `MAX_TEAM_SIZE` | 5 | Players per team |
| `TIMEZONE` | America/Los_Angeles | Time zone for end dates and when each day rolls over |
| `PLACEMENT_POINTS` | 10,8,6,5,4,3,2,1 | Starting player placing points (`/admin scoring` overrides) |
| `TEAM_XP_BONUS` | 10,5,3 | Starting team XP bonus (`/admin scoring` overrides) |
| `MILESTONE_XP` | 10000000 | Starting milestone size; 0 = off (`/admin scoring` overrides) |
| `PREDICTION_LOCK_FRACTION` | 0.5 | How far into each day predictions close |
| `ALERT_COOLDOWN_MINUTES` | 20 | Minimum time between overtake DMs |
| `WYNN_API_TOKEN` | — | Optional Wynncraft API token (higher rate limit) |
| `WYNN_OAUTH_URL` | — | Turns on Wynncraft sign-in (see Account verification) |
| `WYNN_OAUTH_SECRET` | — | Application Secret for a private Wynncraft application |
| `OAUTH_WEB_PORT` | 0 | Port for automatic sign-in mode; 0 = code mode |
