"""Human-readable sizes and times that match GNOME conventions."""

from datetime import datetime, timezone

_UNITS = ("kB", "MB", "GB", "TB", "PB")


def format_size(size):
    """Format bytes with SI units, as GLib.format_size and GNOME Files do."""
    if size is None:
        return "Unknown"
    size = int(size)
    sign = "-" if size < 0 else ""
    size = abs(size)
    if size < 1000:
        return f"{sign}{size} byte{'s' if size != 1 else ''}"
    value = float(size)
    for unit in _UNITS:
        value /= 1000
        if value < 1000 or unit == _UNITS[-1]:
            return f"{sign}{value:.1f} {unit}"
    raise AssertionError("unreachable")


def parse_utc(text):
    """Parse SQLite's CURRENT_TIMESTAMP (UTC) into an aware datetime."""
    try:
        return datetime.strptime(text, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def relative_time(moment, now=None):
    """Describe a past moment briefly: "Just now", "5 minutes ago", "Yesterday", "3 Mar"."""
    if moment is None:
        return "Unknown time"
    now = now or datetime.now(timezone.utc)
    seconds = (now - moment).total_seconds()
    if seconds < 45:
        return "Just now"
    if seconds < 3600:
        minutes = max(1, round(seconds / 60))
        return f"{minutes} minute{'s' if minutes != 1 else ''} ago"
    local, today = moment.astimezone(), now.astimezone()
    if local.date() == today.date():
        hours = max(1, int(seconds // 3600))
        return f"{hours} hour{'s' if hours != 1 else ''} ago"
    days = (today.date() - local.date()).days
    if days == 1:
        return f"Yesterday at {local:%H:%M}"
    if days < 7:
        return f"{local:%A} at {local:%H:%M}"
    if local.year == today.year:
        return f"{local.day} {local:%b}"
    return f"{local.day} {local:%b %Y}"
