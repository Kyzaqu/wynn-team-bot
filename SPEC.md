# Emerald Ledger: what the bot should do

This is the plan for the bot: the rules, the features, and the decisions behind them.
Keep it up to date when you change your mind about a rule, and share it along with the code when asking
for changes.

## Goal

**Emerald Ledger** is a Discord bot that runs **The Ascension Cup**, a Wynncraft competition where
teams of up to 5 players race to earn combat XP over a set period. Anyone in the server can follow the
race, check on rival teams, and take part through buttons and slash commands.

## Rules

### Teams
- Up to **5 players** per team.
- Players **join themselves** (button or `/join`), and each person can be on **only one team**. They
  can't switch on their own; an admin can move them.
- Each team gets its own **Discord role** in the team's colour, given automatically on joining.
- Each team gets a **private text and voice channel** in a "Teams" category, made automatically with the
  team and visible only to its role. The bot welcomes new members there.
- Admins can open or close joining at any time.

### Accounts
- Joining requires **signing in with Wynncraft**, so nobody can claim a Minecraft account that isn't
  theirs. Verified players show 🔐.
- If someone claimed an account that isn't theirs, the real owner verifies and takes the spot back.
- The bot uses the primary Minecraft account linked to the player's Wynncraft account.
- A player's Wynncraft privacy settings must allow character data, or their XP can't be counted.

### The race
- One continuous competition with a **set end**: a length (e.g. 7 days) or an exact date and time.
  Admins can move the end while it runs, or end it early.
- Only **combat XP gained after joining or after the start** counts, across all of a player's characters.
  Profession XP doesn't count.
- The bot checks XP every 10 minutes.

### Scoring
A team's score adds up four things:

| Part | When it's awarded | Default |
|---|---|---|
| Player placings | At the end: every player is ranked by XP gained; each place earns points for their team | 1st 10, 2nd 8, 3rd 6, 4th 5, 5th 4, 6th 3, 7th 2, 8th 1 |
| Team XP bonus | At the end: the teams with the most total XP | 1st 10, 2nd 5, 3rd 3 |
| Milestones | Live: each time a team's total XP passes another step | 1 point per 10M XP |
| Bounties & challenges | Live: when won | Set by the admins each time |

- During the race the leaderboard shows **projected** points (as if it ended now).
- The team with the most points wins. **Ties go to the team with more total XP.**
- Players tied on XP share a place.
- All the numbers can be changed with `/admin scoring`.

### Bounties and challenges (admin-only)
- **Bounties**, worth custom points: *first to gain X XP*, *most XP before a deadline*, or *manual*
  (the admin picks the winner, for things the bot can't track, like a raid clear).
- **Team challenges**: two teams, a time window and custom points; the team that gains more XP in the
  window wins. A draw gives no points.

### Daily highlights
- Every midnight (Pacific time) the bot posts the day's **top earner**, top 5 and standings.
  Bragging rights only, no points.

### Predictions
- Players guess **today's top earner**. Picks close halfway through the day.
- Correct picks climb a separate predictions leaderboard; they don't give team points.

## Features

### For players
- Live **scoreboard** with buttons, pinned in a channel and updated every 10 minutes.
- Buttons and commands for: team leaderboard, player leaderboard, today's race, browsing any team,
  their own stats, achievements, bounties, predictions, charts, alerts, and joining.
- **Rival info**: any player can look at any team's members, XP, placings, who's online and achievements.
- **Alerts**: the feed announces a new #1 player and a new leading team, with an extra warning in the final
  hour. Players can opt in to DMs when someone passes them.
- **Charts**: team points over time, team XP over time, XP per day, and each team's players.
- **Achievements** (bragging rights, no points): XP milestones, Big Day, Level Up, Peak Performance,
  Jack of All Classes, Front Runner, Climber, Top of the Day, Daily Grind, Bounty Hunter, MVP, Podium,
  and team ones: Champions, On the Board, Duel Winners, Full Squad, Hive Mind.

### For admins
- Create and delete teams (with roles), add, remove and move players, open or close joining,
  require or drop sign-in.
- Start the competition with a length or end date, change the end, end early.
- Change scoring, give manual point corrections, post bounties and challenges.
- Rename the competition (for new seasons: "The Ascension Cup II").
- Check that every player is verified and visible.

## Decisions and why

| Decision | Why |
|---|---|
| One timed race instead of rounds | Simpler to follow; XP can't be lost to round boundaries |
| Four ways to score | Rewards top individuals (placings), whole-team effort (XP bonus, milestones) and events |
| Projected points on the leaderboard | Keeps the race exciting before final points are awarded |
| Sign-in required to join | Stops people claiming accounts that aren't theirs |
| One team per person, no self-switching | Keeps teams fair |
| Bounties and challenges set by admins only | Admins control the extra points |
| The bot makes team channels | Permissions are always right, so rivals can't read a team's plans |
| Achievements give no points | Fun extras that don't change who wins |
| Daily highlights give no points | Same reason; the race is decided by the scoring above |

## Wishlist

Ideas for later. Move an item into the sections above once it's built.

- [ ] 
- [ ] 

## Known limits

- The bot needs to be running to track XP. If it's off, XP gained meanwhile is counted when it comes back,
  but can't be split by time (for example across midnight or past the end time).
- Wynncraft only reports current totals, so the bot can't see exactly when XP was earned.
- Players who hide character data in Wynncraft can't be tracked.
- The XP-based achievement targets are guesses and may need tuning.

## Server layout

| Category | Channel | Type | Purpose | Who can post |
|---|---|---|---|---|
| Info | #welcome | Text | Intro and links | Admins |
| | #rules | Text | Server and cup rules | Admins |
| | #announcements | Announcement | News from the admins | Admins |
| | #how-to-join | Text | How to sign in and join a team | Admins |
| The Ascension Cup | #scoreboard | Text | Live scoreboard and buttons (`/admin scoreboard`) | Bot only |
| | #cup-feed | Text | Lead changes, milestones, highlights, achievements (`/admin channel`) | Bot only |
| | #bounties | Text | Bounties and challenges, and discussion | Everyone |
| | #bot-commands | Text | Slash commands like `/player` and `/chart` | Everyone |
| | #trash-talk | Text | Friendly rivalry | Everyone |
| Teams | #team-name (one per team) | Text | Private team chat (made by the bot) | That team's role |
| | Team Name VC (one per team) | Voice | Private team voice (made by the bot) | That team's role |
| Community | #general, #party-finder, #screenshots, #trading | Text | Everyday chat | Everyone |
| Voice | Lobby, Grinding, Raid Party 1 and 2 (limit 4), AFK | Voice | Hanging out and playing | Everyone |
| Staff | #admin-chat, #bot-admin | Text | Admin talk and `/admin` commands | Admins |

Team name ideas (Wynncraft towns): Ragni Rangers, Detlas Dragons, Almuj Sandstorm, Nemract Tide,
Cinfras Blades, Corkus Cogs, Thesead Wolves, Llevigar Mages.
