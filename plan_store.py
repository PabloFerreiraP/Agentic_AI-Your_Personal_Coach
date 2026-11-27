"""Saved training plan: parse the coach's plan block, store it, match Strava."""

import json
import re
from datetime import date, timedelta
from pathlib import Path

DATA = Path(__file__).with_name("data")
PLAN_PATH = DATA / "plan.json"
WEEKS_PATH = DATA / "completed_weeks.json"
CODE_FENCE = re.compile(r"```[^\n`]*\n?(.*?)```", re.DOTALL)
SESSION_OBJECT = re.compile(
    r'\{\s*"date"\s*:\s*"\d{4}-\d{2}-\d{2}"[^{}]*\}',
    re.DOTALL,
)
ACTIVITIES = {
    "Run", "Indoor run", "Bike", "Indoor bike", "Swim", "Strength",
    "Walk", "Hike", "Row", "Elliptical", "Mobility",
}
RUN_SPORTS = {"Run", "Trail run", "Virtual run"}
RIDE_SPORTS = {"Ride", "Gravel ride", "Mountain bike", "E-bike", "Virtual ride"}


def _even_km(value):
    number = float(value)
    if number <= 0:
        return None
    rounded = int(round(number))
    if rounded % 2:
        rounded += 1 if number >= rounded else -1
    return rounded if rounded >= 2 else 2


def _minutes(value):
    number = int(round(float(value)))
    if number <= 0 or number > 600:
        return None
    return number


def parse_sessions(raw):
    """Keep well-formed sessions. Drop the rest."""
    if not isinstance(raw, list):
        return []
    sessions = []
    for item in raw[:120]:
        if not isinstance(item, dict):
            continue
        activity = item.get("activity")
        if activity not in ACTIVITIES:
            continue
        try:
            day = date.fromisoformat(str(item.get("date")))
        except (TypeError, ValueError):
            continue
        km = item.get("km")
        minutes = item.get("minutes")
        distance = None if km in (None, "") else _even_km(km)
        duration = None if minutes in (None, "") else _minutes(minutes)
        if distance is None and duration is None:
            continue
        if distance is not None and duration is not None:
            if activity in {"Swim", "Strength", "Row", "Elliptical", "Mobility"}:
                distance = None
            else:
                duration = None
        sessions.append({
            "date": day.isoformat(),
            "activity": activity,
            "km": distance,
            "minutes": duration,
        })
    return sessions


def _sessions_from_blob(blob):
    """Sessions from a JSON array, one object, or several objects in a row."""
    blob = (blob or "").strip()
    if not blob:
        return []
    try:
        raw = json.loads(blob)
    except json.JSONDecodeError:
        raw = None
    if isinstance(raw, dict):
        raw = [raw]
    if isinstance(raw, list):
        sessions = parse_sessions(raw)
        if sessions:
            return sessions
    objects = []
    for match in SESSION_OBJECT.finditer(blob):
        try:
            objects.append(json.loads(match.group(0)))
        except json.JSONDecodeError:
            continue
    return parse_sessions(objects)


def _unique_sessions(sessions):
    seen = set()
    unique = []
    for item in sessions:
        key = (item["date"], item["activity"], item.get("km"), item.get("minutes"))
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
    return unique


def split_plan(text):
    """Return the prose and the sessions. The JSON never stays in the prose."""
    if not text:
        return "", []
    sessions = []

    def absorb_fence(match):
        found = _sessions_from_blob(match.group(1))
        if not found:
            return match.group(0)
        sessions.extend(found)
        return ""

    visible = CODE_FENCE.sub(absorb_fence, text)
    matches = list(SESSION_OBJECT.finditer(visible))
    if matches:
        span = visible[matches[0].start():matches[-1].end()]
        found = _sessions_from_blob(span)
        if found:
            sessions.extend(found)
            before = re.sub(r"[\s\[,]*$", "", visible[:matches[0].start()])
            after = re.sub(r"^[\s\],]*", "", visible[matches[-1].end():])
            visible = f"{before}\n{after}"
    visible = re.sub(r"(?im)^\(omitted\)\.?\s*$", "", visible)
    visible = re.sub(r"\n{3,}", "\n\n", visible).strip()
    return visible, _unique_sessions(sessions)


def latest_sessions(messages):
    for message in reversed(messages or []):
        if not isinstance(message, dict) or message.get("role") != "assistant":
            continue
        _, sessions = split_plan(message.get("content") or "")
        if sessions:
            return sessions
    return []


def load_plan():
    if not PLAN_PATH.exists():
        return {}
    try:
        data = json.loads(PLAN_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(data, dict):
        return {}
    data["sessions"] = parse_sessions(data.get("sessions"))
    return data


def clear_plan():
    """Remove the saved sessions and any completed weeks tied to them."""
    for path in (PLAN_PATH, WEEKS_PATH):
        if path.exists():
            path.unlink()


def save_plan(sessions):
    clean = parse_sessions(sessions)
    if not clean:
        raise ValueError("The plan has no sessions to save.")
    DATA.mkdir(exist_ok=True)
    payload = {"saved_on": date.today().isoformat(), "sessions": clean}
    PLAN_PATH.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return payload


def session_label(session):
    if session.get("km"):
        amount = f"{int(session['km'])} km"
    else:
        amount = f"{int(session['minutes'])} min"
    return f"{session['activity']} {amount}"


def _matches(planned, activity):
    sport = activity.get("sport") or ""
    name = (activity.get("name") or "").lower()
    if planned in {"Run", "Indoor run"}:
        return sport in RUN_SPORTS
    if planned in {"Bike", "Indoor bike"}:
        return sport in RIDE_SPORTS
    if planned == "Swim":
        return sport == "Swim"
    if planned == "Strength":
        return sport in {"Weight training", "Workout"} and "yoga" not in name and "elliptical" not in name
    if planned == "Walk":
        return sport == "Walk"
    if planned == "Hike":
        return sport == "Hike"
    if planned == "Row":
        return sport in {"Kayaking", "Canoeing", "Stand-up paddle", "Rowing"} or "row" in name
    if planned == "Elliptical":
        return "elliptical" in name or "elípt" in name
    if planned == "Mobility":
        return any(word in name for word in ("yoga", "mobility", "stretch"))
    return False


def week_monday(day):
    """Monday of the week that contains day."""
    return day - timedelta(days=day.weekday())


def week_session_target(monday, today, race_day, days_per_week):
    """How many sessions that Monday-start week should contain. None if the week is over."""
    week_end = monday + timedelta(days=6)
    if today > week_end:
        return None
    if race_day is not None and monday > race_day:
        return 0
    start = today if monday <= today <= week_end else monday
    end = week_end
    if race_day is not None and monday <= race_day <= week_end:
        end = race_day
    if end < start:
        return 0
    return min(int(days_per_week), (end - start).days + 1)


def week_count_issues(sessions, days_per_week, today, race_day):
    """Weeks whose session count is not the profile's training days."""
    counts = {}
    for item in sessions or []:
        try:
            day = date.fromisoformat(item["date"])
        except (TypeError, ValueError, KeyError):
            continue
        if day < today:
            continue
        monday = week_monday(day)
        counts.setdefault(monday, set()).add(day)
    if race_day is not None and race_day >= today:
        monday = week_monday(today)
        last = week_monday(race_day)
        while monday <= last:
            counts.setdefault(monday, set())
            monday += timedelta(days=7)
    issues = []
    for monday, days in sorted(counts.items()):
        target = week_session_target(monday, today, race_day, days_per_week)
        if target is None or len(days) == target:
            continue
        issues.append((monday, len(days), target))
    return issues


def _even_indexes(count, keep):
    if keep >= count:
        return list(range(count))
    if keep <= 0:
        return []
    if keep == 1:
        return [count - 1]
    return [round(i * (count - 1) / (keep - 1)) for i in range(keep)]


def _session_template(pool, default_activity):
    runs = [item for item in pool if item.get("activity") in {"Run", "Indoor run"} and item.get("km")]
    if runs:
        km = min(int(item["km"]) for item in runs)
        return {"activity": "Run", "km": km if km % 2 == 0 else km + 1, "minutes": None}
    if pool:
        sample = pool[0]
        return {
            "activity": sample.get("activity") or default_activity,
            "km": sample.get("km"),
            "minutes": sample.get("minutes"),
        }
    if default_activity in {"Swim", "Strength", "Row", "Elliptical", "Mobility"}:
        return {"activity": default_activity, "km": None, "minutes": 30}
    return {"activity": default_activity, "km": 4, "minutes": None}


def fit_training_days(sessions, days_per_week, today, race_day, default_activity="Run"):
    """Each week from today through the race has exactly the profile's training days."""
    if not days_per_week:
        return list(sessions or [])
    days_per_week = int(days_per_week)
    by_date = {}
    untouched = []
    for item in sessions or []:
        try:
            day = date.fromisoformat(item["date"])
        except (TypeError, ValueError, KeyError):
            continue
        if day < today or (race_day is not None and day > race_day):
            untouched.append(dict(item))
            continue
        by_date.setdefault(day, dict(item))
    if race_day is not None and race_day >= today:
        first = week_monday(today)
        last = week_monday(race_day)
    elif by_date:
        first = week_monday(min(by_date))
        last = week_monday(max(by_date))
    else:
        return untouched
    fitted = list(untouched)
    pool = list(by_date.values())
    monday = first
    while monday <= last:
        target = week_session_target(monday, today, race_day, days_per_week)
        week_end = monday + timedelta(days=6)
        start = today if monday <= today <= week_end else monday
        end = week_end
        if race_day is not None and monday <= race_day <= week_end:
            end = race_day
        if target is None or target <= 0 or end < start:
            monday += timedelta(days=7)
            continue
        window = []
        day = start
        while day <= end:
            window.append(day)
            day += timedelta(days=1)
        existing = [by_date[day] for day in window if day in by_date]
        if len(existing) > target:
            chosen = [existing[index] for index in _even_indexes(len(existing), target)]
        else:
            chosen = list(existing)
            free = [day for day in window if day not in by_date]
            need = target - len(chosen)
            template = _session_template(existing or pool, default_activity)
            for index in _even_indexes(len(free), need):
                added = dict(template)
                added["date"] = free[index].isoformat()
                chosen.append(added)
        if race_day in window and not any(item["date"] == race_day.isoformat() for item in chosen):
            if chosen:
                chosen.pop()
            added = dict(_session_template(existing or pool, default_activity))
            added["date"] = race_day.isoformat()
            chosen.append(added)
        fitted.extend(chosen)
        monday += timedelta(days=7)
    fitted.sort(key=lambda item: item["date"])
    return fitted


def weeks_until(start, end):
    """Monday dates from the week of start through the week of end."""
    monday = week_monday(start)
    last = week_monday(end)
    if last < monday:
        monday = last
    earliest = last - timedelta(weeks=52)
    if monday < earliest:
        monday = earliest
    weeks = []
    while monday <= last:
        weeks.append(monday)
        monday += timedelta(days=7)
    return weeks


def load_completed_weeks(goal_date):
    """Mondays saved for this race. A different race date starts empty."""
    if not isinstance(goal_date, str) or not WEEKS_PATH.exists():
        return []
    try:
        data = json.loads(WEEKS_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    if not isinstance(data, dict) or data.get("goal_date") != goal_date:
        return []
    raw = data.get("weeks")
    if not isinstance(raw, list):
        return []
    found = []
    for item in raw:
        try:
            monday = week_monday(date.fromisoformat(str(item))).isoformat()
        except ValueError:
            continue
        if monday not in found:
            found.append(monday)
    found.sort()
    return found


def store_completed_weeks(goal_date, marked):
    """Keep every week whose planned sessions are all done, and return them."""
    saved = set(load_completed_weeks(goal_date))
    by_week = {}
    for item in marked or []:
        try:
            monday = week_monday(date.fromisoformat(item["date"])).isoformat()
        except (TypeError, ValueError):
            continue
        by_week.setdefault(monday, []).append(item)
    for monday, items in by_week.items():
        if items and all(item.get("done") for item in items):
            saved.add(monday)
    ordered = sorted(saved)
    previous = load_completed_weeks(goal_date)
    if ordered != previous:
        DATA.mkdir(exist_ok=True)
        payload = {"goal_date": goal_date, "weeks": ordered}
        WEEKS_PATH.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return ordered


def mark_done(sessions, activities):
    """A Strava activity completes one session of the same sport on the same day."""
    used = set()
    marked = []
    for session in sessions:
        match = None
        for index, activity in enumerate(activities or []):
            if index in used or activity.get("date") != session["date"]:
                continue
            if _matches(session["activity"], activity):
                match = index
                break
        item = dict(session)
        item["done"] = match is not None
        item["strava"] = "" if match is None else (activities[match].get("name") or "")
        if match is not None:
            used.add(match)
        marked.append(item)
    return marked
