def fmt_xp(n) -> str:
    n = int(n or 0)
    for size, suffix in ((1_000_000_000, "B"), (1_000_000, "M"), (1_000, "K")):
        if abs(n) >= size:
            return f"{n / size:.2f}".rstrip("0").rstrip(".") + suffix
    return str(n)


def medal(i: int) -> str:
    return ["🥇", "🥈", "🥉"][i] if i < 3 else f"`#{i + 1}`"


def parse_color(text: str | None) -> int:
    if not text:
        return 0x5865F2
    text = text.strip().lstrip("#")
    try:
        return int(text, 16) & 0xFFFFFF
    except ValueError:
        return 0x5865F2
