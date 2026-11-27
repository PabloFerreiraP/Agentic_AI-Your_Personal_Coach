"""Saved plan on a calendar. Days with a Strava activity are marked."""

import calendar
from datetime import date, timedelta

import streamlit as st

import coach_agent as coach
from athlete import format_target, goal_complete, load_goal, load_profile, profile_complete
from plan_store import (
    fit_training_days,
    load_plan,
    mark_done,
    save_plan,
    session_label,
    store_completed_weeks,
    week_monday,
    weeks_until,
)
from sidebar import pages_and_profile, profile_dialog

with st.sidebar:
    edit_profile = pages_and_profile()

if edit_profile:
    profile_dialog()

st.title("Tracking")
st.caption(
    "Green days have a workout logged on Strava. "
    "A planned session is done when the same sport is logged that day."
)


def shift_month(day, steps):
    month = day.month - 1 + steps
    year = day.year + month // 12
    month = month % 12 + 1
    return date(year, month, 1)


def race_label(goal):
    if (goal.get("name") or "").strip():
        return goal["name"].strip()
    if goal.get("event"):
        return str(goal["event"])
    return "Race"


def activity_mark(activity):
    """Short label for one logged workout, shown under that calendar day."""
    sport = activity.get("sport") or "Activity"
    km = activity.get("km")
    minutes = activity.get("minutes")
    if isinstance(km, (int, float)) and not isinstance(km, bool) and km > 0:
        text = f"{sport} {float(km):g} km"
    elif isinstance(minutes, (int, float)) and not isinstance(minutes, bool) and minutes > 0:
        text = f"{sport} {int(minutes)} min"
    else:
        text = sport
    return f":blue[{text}]"


def week_bar(weeks, completed, planned, today):
    """One segment per week until the race. Completed weeks stay filled."""
    done = set(completed)
    this_week = week_monday(today).isoformat()
    segments = []
    complete_count = 0
    for monday in weeks:
        key = monday.isoformat()
        end = monday + timedelta(days=6)
        if key in done:
            color = "#2D9B4A"
            state = "complete"
            complete_count += 1
        elif key == this_week:
            color = "#FC4C02"
            state = "this week"
        elif end < today and key in planned:
            color = "#E3443A"
            state = "missed"
        else:
            color = "#E4E4E8"
            state = "ahead"
        label = f"{monday.day} {monday.strftime('%b')}"
        title = f"{label} – {end.day} {end.strftime('%b')} · {state}"
        text = label if len(weeks) <= 16 else ""
        segments.append(
            "<div style='flex:1;min-width:0' title='" + title + "'>"
            f"<div style='height:16px;border-radius:4px;background:{color}'></div>"
            "<div style='font-size:11px;line-height:16px;color:#6D6D78;"
            "text-align:center;margin-top:4px;white-space:nowrap;overflow:hidden'>"
            f"{text}</div></div>"
        )
    bar = (
        "<div style='display:flex;gap:6px;align-items:flex-start'>"
        + "".join(segments)
        + "</div>"
    )
    st.markdown(bar, unsafe_allow_html=True)
    return complete_count


@st.cache_data(ttl=600, show_spinner="Reading Strava")
def activities_for(days):
    return coach.recent_activities(days)


plan = load_plan()
sessions = plan.get("sessions") or []
goal = load_goal()
race_day = None
if goal_complete(goal):
    try:
        race_day = date.fromisoformat(goal["date"])
    except ValueError:
        race_day = None

today = date.today()
profile = load_profile()
if sessions and profile_complete(profile):
    discipline = goal.get("discipline") if isinstance(goal, dict) else "Run"
    default = {"Run": "Run", "Bike": "Bike", "Swim": "Swim", "Triathlon": "Run"}.get(discipline, "Run")
    fitted = fit_training_days(
        sessions, int(profile["days_per_week"]), today, race_day, default,
    )
    if [item["date"] for item in fitted] != [item["date"] for item in sessions]:
        save_plan(fitted)
    sessions = fitted
if "track_month" not in st.session_state:
    anchor = race_day or today
    st.session_state.track_month = date(anchor.year, anchor.month, 1)
shown = st.session_state.track_month

earliest = shown
if sessions:
    plan_start = min(date.fromisoformat(item["date"]) for item in sessions)
    earliest = min(earliest, plan_start)
span = 0 if earliest > today else min(365, max(1, (today - earliest).days + 2))

activities = []
if span:
    try:
        loaded = activities_for(span)
        activities = loaded.get("activities") or []
        if loaded.get("source") == "csv_export":
            st.caption("Strava is not connected. The calendar uses the old export.")
    except Exception as error:
        st.caption(f"Could not read Strava. {error}")

marked = mark_done(sessions, activities) if sessions else []

planned_weeks = set()
for item in marked:
    planned_weeks.add(week_monday(date.fromisoformat(item["date"])).isoformat())

if race_day:
    completed = store_completed_weeks(race_day.isoformat(), marked)
    start = week_monday(today)
    if sessions:
        start = min(start, week_monday(date.fromisoformat(min(item["date"] for item in sessions))))
    for monday in completed:
        start = min(start, date.fromisoformat(monday))
    weeks = weeks_until(start, race_day)
    finished = week_bar(weeks, completed, planned_weeks, today)
    days_note = ""
    if profile_complete(profile):
        days_note = f" · {int(profile['days_per_week'])} training days a week"
    st.caption(f"{finished} of {len(weeks)} weeks complete{days_note} · race {race_day.isoformat()}")
elif sessions:
    st.caption("Set the race on Goal to see the weeks until the event.")

if not sessions:
    if race_day:
        detail = "Ask the coach for a plan, then press Save plan. The race date is already on the calendar."
    else:
        detail = "Set the race on Goal, ask the coach for a plan, then press Save plan."
    st.info(detail, title="No plan saved", icon=":material/calendar_month:")

previous, title, nxt = st.columns([1, 2, 1])
if previous.button("Previous", width="stretch"):
    st.session_state.track_month = shift_month(shown, -1)
    st.rerun()
title.markdown(
    f"<p style='text-align:center;font-size:14px;margin:8px 0 0'>"
    f"{shown.strftime('%B %Y')}</p>",
    unsafe_allow_html=True,
)
if nxt.button("Next", width="stretch"):
    st.session_state.track_month = shift_month(shown, 1)
    st.rerun()

by_day = {}
for item in marked:
    by_day.setdefault(item["date"], []).append(item)
strava_by_day = {}
for activity in activities:
    day_key = activity.get("date")
    if isinstance(day_key, str):
        strava_by_day.setdefault(day_key, []).append(activity)
headers = st.columns(7)
for header, name in zip(headers, ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")):
    header.caption(name)
weeks = calendar.Calendar(firstweekday=0).monthdatescalendar(shown.year, shown.month)
for week in weeks:
    cells = st.columns(7)
    for cell, day in zip(cells, week):
        with cell:
            outside = day.month != shown.month
            logged = strava_by_day.get(day.isoformat(), [])
            if outside:
                number = f":gray[{day.day}]"
            elif logged:
                number = f"**:green[{day.day}]**"
            else:
                number = f"**{day.day}**"
            lines = [number]
            if race_day == day:
                label = race_label(goal) if goal_complete(goal) else "Race"
                lines.append(f":orange[Race · {label}]")
            if not outside:
                for activity in logged:
                    lines.append(activity_mark(activity))
                for item in by_day.get(day.isoformat(), []):
                    text = session_label(item)
                    if item["done"]:
                        lines.append(f":green[✓ {text}]")
                    elif day < today:
                        lines.append(f":red[{text}]")
                    else:
                        lines.append(f":orange[{text}]")
            st.markdown("  \n".join(lines))

if race_day and goal_complete(goal):
    st.caption(f"Race on {race_day.isoformat()} · target {format_target(goal)}")
