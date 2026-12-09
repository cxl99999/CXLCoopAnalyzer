"""Use the difficulty stored by the SC2 lobby for both Games and Statistics."""

PLUS = "Brutal+"
LOW = "Brutal+ 1–3"
HIGH = "Brutal+ 4–6"
WEEKLY = "Mutation"
CUSTOM = "Custom mutation"
BANDS = {LOW: range(1, 4), HIGH: range(4, 7)}
UNKNOWN_HELP = "{count} Brutal+ games have an unknown level. They appear only under Brutal+."


def plus_level(record):
    """Return 0 for regular games, 1–6 for a known tier or None for unspecified Plus."""
    raw = record.brutal_plus
    label = (record.ext_difficulty or "").strip()
    if label.startswith("B+"):
        suffix = label[2:].strip()
    elif label.startswith("Brutal+"):
        suffix = label[7:].strip()
    else:
        suffix = None
    if type(raw) is str and raw in ("0", "1", "2", "3", "4", "5", "6"):
        raw = int(raw)
    numeric = raw if type(raw) is int and 1 <= raw <= 6 else None
    if suffix:
        if suffix not in ("1", "2", "3", "4", "5", "6"):
            return None
        text_level = int(suffix)
        if numeric is not None:
            return numeric if numeric == text_level else None
        # Some old records have only the derived B+N label. An invalid
        # numeric tier from another source is conflicting evidence.
        return text_level if raw in (None, False, "") or type(raw) is bool else None
    if numeric is not None:
        return numeric
    return None if raw or suffix is not None else 0


def difficulty_text(value, translate):
    """Translate known lobby difficulties while preserving replay and search keys."""
    if not value or translate(PLUS) == PLUS:
        return value or ""
    def component(part):
        name = part.strip()
        for prefix in ("Brutal+", "B+"):
            if name.startswith(prefix):
                level = name[len(prefix):].strip()
                if level in ("1", "2", "3", "4", "5", "6"):
                    return translate("Brutal+ {level}").format(level=level)
        return translate(name) if name in ("Casual", "Normal", "Hard", "Brutal", PLUS) else part
    return "/".join(component(part) for part in value.split("/"))


def display_difficulty(record, translate):
    level = plus_level(record)
    if level is None:
        return translate(PLUS)
    if level:
        return translate("Brutal+ {level}").format(level=level)
    return difficulty_text(record.ext_difficulty, translate)


def matches(record, selection):
    if selection == WEEKLY:
        return bool(record.weekly)
    if selection == CUSTOM:
        return bool(record.extension and not record.weekly)
    level = plus_level(record)
    if selection == PLUS:
        return level != 0
    if selection in BANDS:
        return level in BANDS[selection]
    return level == 0 and selection in (record.difficulty or ())


def unknown_help(rows, translate):
    count = sum(plus_level(record) is None for record in rows)
    return translate(UNKNOWN_HELP).format(count=count) if count else ""


def stats_rows(records, difficulty_filter, selection, include_plus):
    """Preserve SCO's exclusion of mixed ordinary difficulties if either side is excluded."""
    excluded = {value for value in (difficulty_filter or ()) if isinstance(value, str)}
    band = BANDS.get(selection)
    selected = []
    for record in records:
        level = plus_level(record)
        if level != 0:
            if include_plus and (band is None or level in band):
                selected.append(record)
        elif not excluded.intersection(record.difficulty or ()):
            selected.append(record)
    return selected

