"""Progress charts, drawn with matplotlib to fit Discord's dark theme."""
import io
from datetime import datetime
from functools import partial

import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.ticker import FuncFormatter, MaxNLocator  # noqa: E402

from utils import fmt_xp  # noqa: E402

BG, PANEL, TEXT, MUTED, GRID = "#2b2d31", "#313338", "#f2f3f5", "#b5bac1", "#3f4147"
FALLBACK = ["#5865f2", "#57f287", "#fee75c", "#eb459e", "#ed4245", "#3ba55d", "#faa61a", "#00b0f4", "#9b59b6", "#e67e22"]

CHART_KINDS = {
    "points": "Team points over time",
    "xp": "Team XP over time",
    "rounds": "XP per day, by team",
    "players": "Players' XP over time (one team)",
}


def _color(c: int, i: int) -> str:
    r, g, b = (c >> 16) & 255, (c >> 8) & 255, c & 255
    if c == 0 or (0.299 * r + 0.587 * g + 0.114 * b) < 50:  # unset or too dark to see
        return FALLBACK[i % len(FALLBACK)]
    return f"#{c:06x}"


def _figure(title):
    fig, ax = plt.subplots(figsize=(9, 4.8), dpi=110)
    fig.patch.set_facecolor(BG)
    ax.set_facecolor(PANEL)
    ax.set_title(title, color=TEXT, fontsize=14, fontweight="bold", loc="left", pad=12)
    ax.tick_params(colors=MUTED)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(GRID)
    ax.grid(True, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    return fig, ax


def _finish(fig, ax, legend=True) -> io.BytesIO:
    if legend and ax.get_legend_handles_labels()[0]:
        n = len(ax.get_legend_handles_labels()[0])
        ax.legend(frameon=False, labelcolor=TEXT, loc="lower right", bbox_to_anchor=(1, 1.0),
                  ncol=min(n, 5), fontsize=9, borderaxespad=0.3)
    fig.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="png", facecolor=BG)
    plt.close(fig)
    buf.seek(0)
    return buf


def _empty(title, message):
    fig, ax = _figure(title)
    ax.set_xticks([]), ax.set_yticks([])
    ax.text(0.5, 0.5, message, ha="center", va="center", color=MUTED, fontsize=12, transform=ax.transAxes)
    return _finish(fig, ax, legend=False)


def line_chart(title, series, value="xp", step=False) -> io.BytesIO:
    """series: list of (label, color_int, [rows with ts and the value])."""
    if not any(len(rows) >= 1 for _, _, rows in series):
        return _empty(title, "No data yet. Charts fill in as the competition runs.")
    fig, ax = _figure(title)
    for i, (label, color, rows) in enumerate(series):
        if not rows:
            continue
        xs = [datetime.fromtimestamp(r["ts"]) for r in rows]
        ys = [r[value] for r in rows]
        c = _color(color, i)
        if step:
            ax.step(xs, ys, where="post", label=label, color=c, linewidth=2.4)
        else:
            ax.plot(xs, ys, label=label, color=c, linewidth=2.4)
        ax.annotate(fmt_xp(ys[-1]) if value == "xp" else str(ys[-1]), (xs[-1], ys[-1]), xytext=(6, 0),
                    textcoords="offset points", color=c, fontsize=9, va="center", fontweight="bold")
    if value == "xp":
        ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: fmt_xp(v)))
    else:
        ax.yaxis.set_major_locator(MaxNLocator(integer=True))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %d\n%H:%M"))
    ax.set_ylim(bottom=0)
    return _finish(fig, ax)


def rounds_chart(title, rounds, teams) -> io.BytesIO:
    """rounds: [(round_number, {team_id: xp})]; teams: list of team dicts."""
    if not rounds or not teams:
        return _empty(title, "No days yet.")
    rounds = rounds[-12:]  # keep it readable
    fig, ax = _figure(title)
    width = 0.8 / len(teams)
    for i, t in enumerate(teams):
        xs = [k + i * width - 0.4 + width / 2 for k in range(len(rounds))]
        ys = [r[1].get(t["id"], 0) for r in rounds]
        ax.bar(xs, ys, width=width * 0.92, label=t["name"], color=_color(t["color"], i))
    ax.set_xticks(range(len(rounds)), [f"Day {n}" for n, _ in rounds])
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: fmt_xp(v)))
    ax.grid(axis="x", visible=False)
    return _finish(fig, ax)


def prepare(db, kind, team_id=None):
    """Read the data now (database stays on the main thread) and return a function that draws it.
    Call the returned function in a thread: drawing takes a moment."""
    teams = db.teams()
    if kind == "points":
        return partial(line_chart, "Team points (projected)", [(t["name"], t["color"], db.history("t", t["id"])) for t in teams],
                       value="points", step=True)
    if kind == "xp":
        return partial(line_chart, "Team XP gained", [(t["name"], t["color"], db.history("t", t["id"])) for t in teams])
    if kind == "rounds":
        return partial(rounds_chart, "XP per day", db.team_xp_per_round(), teams)
    if kind == "players":
        t = db.team(team_id) if team_id else (teams[0] if teams else None)
        if not t:
            return partial(_empty, "Players", "No teams yet.")
        series = [(p["username"], 0, db.history("p", p["uuid"])) for p in db.players(t["id"])]
        return partial(line_chart, f"{t['name']}: XP gained per player", series)
    raise ValueError(kind)
