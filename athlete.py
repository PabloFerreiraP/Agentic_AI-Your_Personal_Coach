"""Athlete profile and the saved race goal. Body weight lives on the profile."""

import json
from pathlib import Path

import coach_agent as coach

DATA = Path(__file__).with_name("data")
PROFILE_PATH = DATA / "athlete_profile.json"
GOAL_PATH = DATA / "goal.json"


def load_profile():
    if not PROFILE_PATH.exists():
        return {}
    try:
        data = json.loads(PROFILE_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value


def profile_complete(profile):
    sex = profile.get("sex")
    height = _number(profile.get("height_cm"))
    weight = _number(profile.get("weight_kg"))
    age = _number(profile.get("age"))
    days = _number(profile.get("days_per_week"))
    return (
        sex in {"Female", "Male"}
        and height is not None and 120 <= height <= 230
        and weight is not None and 30 <= weight <= 250
        and age is not None and 14 <= age <= 90
        and days is not None and 1 <= days <= 7
        and isinstance(profile.get("location"), str)
        and 2 <= len(profile["location"].strip()) <= 80
    )


def _write_profile(profile):
    DATA.mkdir(exist_ok=True)
    PROFILE_PATH.write_text(json.dumps(profile, indent=2) + "\n", encoding="utf-8")


def save_profile(profile):
    """Store the profile, including the only body weight the coach uses."""
    _write_profile(profile)


def clear_profile():
    if PROFILE_PATH.exists():
        PROFILE_PATH.unlink()


def load_goal():
    if not GOAL_PATH.exists():
        return {}
    try:
        data = json.loads(GOAL_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def goal_complete(goal):
    if goal.get("discipline") not in {"Run", "Bike", "Swim", "Triathlon"}:
        return False
    if not isinstance(goal.get("date"), str):
        return False
    hours = _number(goal.get("target_h"))
    minutes = _number(goal.get("target_m"))
    seconds = _number(goal.get("target_s"))
    if hours is None or minutes is None or seconds is None:
        return False
    if not (0 <= hours <= 48 and 0 <= minutes <= 59 and 0 <= seconds <= 59):
        return False
    if hours * 3600 + minutes * 60 + seconds <= 0:
        return False
    if goal["discipline"] == "Run":
        return _number(goal.get("distance_km")) is not None
    if goal["discipline"] == "Bike":
        return _number(goal.get("distance_km")) is not None
    if goal["discipline"] == "Swim":
        return _number(goal.get("distance_m")) is not None
    return isinstance(goal.get("event"), str) and bool(goal.get("event"))


def save_goal(goal):
    DATA.mkdir(exist_ok=True)
    GOAL_PATH.write_text(json.dumps(goal, indent=2) + "\n", encoding="utf-8")


def clear_goal():
    if GOAL_PATH.exists():
        GOAL_PATH.unlink()


def format_target(goal):
    """Finish duration, such as '1 h 45 min', not a time of day."""
    hours = int(goal["target_h"])
    minutes = int(goal["target_m"])
    seconds = int(goal["target_s"])
    parts = []
    if hours:
        parts.append(f"{hours} h")
    if minutes or (hours and seconds) or not parts:
        parts.append(f"{minutes} min")
    if seconds:
        parts.append(f"{seconds} s")
    return " ".join(parts)


def format_goal(goal):
    parts = [goal["discipline"]]
    if goal.get("event"):
        parts.append(str(goal["event"]))
    distance_km = _number(goal.get("distance_km"))
    distance_m = _number(goal.get("distance_m"))
    if distance_km is not None:
        parts.append(f"{float(distance_km):g} km")
    if distance_m is not None:
        parts.append(f"{int(distance_m)} m")
    parts.append(str(goal["date"]))
    if goal.get("name"):
        parts.append(str(goal["name"]))
    return " · ".join(parts)


def opening_line():
    if goal_complete(load_goal()):
        return "Ready when you are."
    return "Set the race on Goal. I will plan from that."


def system_prompt():
    profile = load_profile()
    if profile_complete(profile):
        weight = float(profile["weight_kg"])
        days = int(profile["days_per_week"])
        clause = (
            f"\n\nAthlete profile, saved by the athlete. Use every field below. Do not ask for them again.\n"
            f"- Sex: {profile['sex']}. Age: {int(profile['age'])}. "
            f"Height: {int(profile['height_cm'])} cm. Weight: {weight:g} kg. "
            "Use these for heat, fueling, recovery, and how hard a session should feel. "
            "Do not comment on body weight or age unless the athlete asks.\n"
            f"- Training days per week: {days}. Use this number unless the athlete asks, in this chat, for fewer or more sessions. "
            "That request replaces this number for the whole plan until they change it again. "
            f"If they have not asked, every full Monday-Sunday week has {days} sessions and {7 - days} rest days. "
            "Rest days are omitted from the plan block. "
            "Do not copy a web plan's number of days. Do not fill the week because Strava shows more activity.\n"
            f"- The week that contains today is partial: schedule only the days from today through Sunday, "
            f"and never more than the number of days in force. "
            "If the race falls before Sunday, stop on the race date and use whichever limit is smaller.\n"
            "- An easier week keeps the same number of sessions and shortens them, unless the athlete asked to drop a day.\n"
            f"- Current location: {profile['location'].strip()}. "
            "That is where they train. Call get_weather with that city. "
            "Do not ask where they train unless they name a different place.\n"
            "Distances and paces still come from get_strava_load."
        )
    else:
        clause = (
            "\n\nThe athlete has not saved sex, age, height, weight, training days, and location. "
            "Do not invent them and do not ask for them."
        )
    goal = load_goal()
    if goal_complete(goal):
        clause += (
            f"\n\nSaved goal: {format_goal(goal)}. "
            f"Target finish time: {format_target(goal)}. "
            "That duration is how long the athlete plans to take to finish the race. "
            "It is not the start time of day. "
            "This saved goal is the only sports objective. Never ask what the objective is. "
            "Count the weeks from today to that date. "
            "The target time is the athlete's goal, not a measured pace. "
            "Training paces still come from get_strava_load. "
            "Use the target only to judge whether the date is realistic."
        )
    else:
        clause += (
            "\n\nThe athlete has not saved a race goal yet. "
            "Do not ask what the objective is. Tell them to set the race on the Goal page."
        )
    return coach.COACH + clause
