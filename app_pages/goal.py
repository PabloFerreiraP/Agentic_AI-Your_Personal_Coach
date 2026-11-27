"""The race the coach plans toward: discipline, distance, date, and target time."""

from datetime import date

import streamlit as st

from athlete import format_goal, format_target, goal_complete, load_goal, save_goal
from sidebar import pages_and_profile, profile_dialog

RUN_DISTANCES = {
    "5 km": 5.0,
    "10 km": 10.0,
    "Half marathon": 21.1,
    "Marathon": 42.2,
}
SWIM_DISTANCES = {
    "400 m": 400,
    "750 m": 750,
    "1500 m": 1500,
    "3800 m": 3800,
}
TRI_EVENTS = ["Sprint", "Olympic", "70.3", "Ironman"]

with st.sidebar:
    edit_profile = pages_and_profile()

if edit_profile:
    profile_dialog()

st.title("Goal")
st.caption("The coach plans toward this race. Saving again replaces it.")

saved = load_goal()
if goal_complete(saved):
    with st.container(border=True):
        st.markdown(f"**{format_goal(saved)}**")
        st.caption(f"Target time {format_target(saved)}")
else:
    st.info(
        "Save a race and the coach uses it as your objective.",
        title="No goal yet",
        icon=":material/flag:",
    )
if "goal_discipline" not in st.session_state and saved.get("discipline"):
    st.session_state.goal_discipline = saved["discipline"]

discipline = st.segmented_control(
    "Discipline",
    ["Run", "Bike", "Swim", "Triathlon"],
    key="goal_discipline",
    width="stretch",
)

event = None
if discipline == "Run":
    options = [*RUN_DISTANCES, "Other"]
    if "goal_event" not in st.session_state and saved.get("event") in options:
        st.session_state.goal_event = saved["event"]
    if st.session_state.get("goal_event") not in options and "goal_event" in st.session_state:
        st.session_state.goal_event = None
    event = st.selectbox("Distance", options, index=None, placeholder="Choose", key="goal_event")
    if event in RUN_DISTANCES:
        st.session_state.goal_distance_km = RUN_DISTANCES[event]
elif discipline == "Swim":
    options = [*SWIM_DISTANCES, "Other"]
    if "goal_event" not in st.session_state and saved.get("event") in options:
        st.session_state.goal_event = saved["event"]
    if st.session_state.get("goal_event") not in options and "goal_event" in st.session_state:
        st.session_state.goal_event = None
    event = st.selectbox("Distance", options, index=None, placeholder="Choose", key="goal_event")
    if event in SWIM_DISTANCES:
        st.session_state.goal_distance_m = SWIM_DISTANCES[event]
elif discipline == "Triathlon":
    if "goal_event" not in st.session_state and saved.get("event") in TRI_EVENTS:
        st.session_state.goal_event = saved["event"]
    if st.session_state.get("goal_event") not in TRI_EVENTS and "goal_event" in st.session_state:
        st.session_state.goal_event = None
    event = st.selectbox("Format", TRI_EVENTS, index=None, placeholder="Choose", key="goal_event")

details_ready = discipline == "Bike" or event is not None
if details_ready:
    saved_date = None
    if isinstance(saved.get("date"), str):
        try:
            saved_date = date.fromisoformat(saved["date"])
        except ValueError:
            saved_date = None
    with st.form("race_goal", clear_on_submit=False):
        distance_km = None
        distance_m = None
        if discipline in {"Run", "Bike"} and (discipline == "Bike" or event == "Other"):
            distance_kwargs = {
                "min_value": 1.0,
                "max_value": 500.0,
                "step": 0.1,
                "format": "%0.1f",
                "placeholder": "km",
                "key": "goal_distance_km",
            }
            if "goal_distance_km" not in st.session_state:
                stored = saved.get("distance_km")
                distance_kwargs["value"] = None if stored is None else float(stored)
            distance_km = st.number_input("Distance (km)", **distance_kwargs)
        elif discipline == "Run" and event in RUN_DISTANCES:
            distance_km = RUN_DISTANCES[event]
            st.caption(f"{distance_km:g} km")
        elif discipline == "Swim" and event == "Other":
            distance_kwargs = {
                "min_value": 50,
                "max_value": 10000,
                "step": 50,
                "placeholder": "m",
                "key": "goal_distance_m",
            }
            if "goal_distance_m" not in st.session_state:
                distance_kwargs["value"] = saved.get("distance_m")
            distance_m = st.number_input("Distance (m)", **distance_kwargs)
        elif discipline == "Swim" and event in SWIM_DISTANCES:
            distance_m = SWIM_DISTANCES[event]
            st.caption(event)

        date_kwargs = {"format": "YYYY-MM-DD", "key": "goal_date"}
        if "goal_date" not in st.session_state:
            date_kwargs["value"] = saved_date
        if saved_date is None or saved_date >= date.today():
            date_kwargs["min_value"] = date.today()
        race_date = st.date_input("Date", **date_kwargs)

        st.html(
            '<p style="font-size:14px;line-height:22.4px;font-weight:400;'
            'margin:0;color:rgb(36,36,40);">Target time</p>'
        )
        with st.container(horizontal=True, vertical_alignment="bottom"):
            hour_kwargs = {"min_value": 0, "max_value": 48, "step": 1, "key": "goal_hours"}
            minute_kwargs = {"min_value": 0, "max_value": 59, "step": 1, "key": "goal_minutes"}
            second_kwargs = {"min_value": 0, "max_value": 59, "step": 1, "key": "goal_seconds"}
            if "goal_hours" not in st.session_state:
                hour_kwargs["value"] = saved.get("target_h")
            if "goal_minutes" not in st.session_state:
                minute_kwargs["value"] = saved.get("target_m")
            if "goal_seconds" not in st.session_state:
                second_kwargs["value"] = 0 if saved.get("target_s") is None else saved.get("target_s")
            hours = st.number_input("Hours", **hour_kwargs)
            minutes = st.number_input("Minutes", **minute_kwargs)
            seconds = st.number_input("Seconds", **second_kwargs)

        name_kwargs = {"placeholder": "Optional", "key": "goal_name"}
        if "goal_name" not in st.session_state:
            name_kwargs["value"] = saved.get("name") or ""
        name = st.text_input("Race name", **name_kwargs)
        submitted = st.form_submit_button("Save goal", type="primary", width="stretch")

    saved_notice = st.session_state.pop("goal_saved", False)
    if submitted:
        goal = {
            "discipline": discipline,
            "event": event,
            "distance_km": None if distance_km is None else round(float(distance_km), 1),
            "distance_m": None if distance_m is None else int(distance_m),
            "date": None if race_date is None else race_date.isoformat(),
            "target_h": None if hours is None else int(hours),
            "target_m": None if minutes is None else int(minutes),
            "target_s": 0 if seconds is None else int(seconds),
            "name": (name or "").strip(),
        }
        if not goal_complete(goal):
            st.warning(
                "Choose the discipline, the distance or format, the date, and a target time.",
                title="Goal incomplete",
            )
        else:
            save_goal(goal)
            st.session_state.goal_saved = True
            st.rerun()
    if saved_notice:
        st.success("Goal saved")
