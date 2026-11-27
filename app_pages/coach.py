"""Coach chat. Plans use the weight saved in the profile."""

import json

import coach_agent as coach
import streamlit as st
from athlete import (
    clear_goal,
    clear_profile,
    goal_complete,
    load_goal,
    load_profile,
    opening_line,
    profile_complete,
    system_prompt,
)
from plan_store import clear_plan, latest_sessions, save_plan, split_plan
from sidebar import pages_and_profile, profile_dialog

OPENING = coach.OPENING


def step_label(name, arguments):
    if name == "get_weather":
        return f"Forecast for {arguments.get('city', '')}"
    if name == "get_strava_load":
        return f"Training load, last {arguments.get('days', '')} days"
    if name == "search_guide":
        return "Triathlon guide"
    if name == "search_web":
        return "Web search"
    if name == "write_plan":
        return "Writing the plan"
    return name


def step_detail(name, arguments, result):
    if isinstance(result, str):
        return result
    if name == "get_weather":
        today = result["forecast"][0]
        return (
            f"{result['city']}: {today['sky']}, {today['max_c']} C, "
            f"rain {today['rain_chance']}%, wind {today['wind_kmh']} km/h"
        )
    if name == "get_strava_load":
        return (
            f"{result.get('source')}: {result.get('activities_in_window')} activities, "
            f"last on {result.get('last_activity')}"
        )
    if name == "search_guide":
        pages = ", ".join(str(item["page"]) for item in result.get("passages", []))
        return f"Question: {arguments.get('question', '')}\n\nPages {pages}"
    if name == "search_web":
        lines = [f"Query: {arguments.get('query', '')}"]
        lines += [f"- [{hit['title']}]({hit['url']})" for hit in result]
        return "\n".join(lines)
    return str(arguments)


def show_steps(steps, live):
    label = ":shimmer[Checking]" if live else f"Checked {len(steps)} sources"
    with st.status(label, type="compact", state="running" if live else "complete", expanded=live) as status:
        for step in steps:
            with st.status(step["label"], type="step", state="complete"):
                st.markdown(step["detail"])
        if not live:
            status.update(label=f"Checked {len(steps)} sources", state="complete", expanded=False)
        return status


def athlete_name():
    if not coach.TOKEN_PATH.exists():
        return None
    try:
        data = json.loads(coach.TOKEN_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    name = data.get("athlete")
    return name if isinstance(name, str) and name else None


def sync_instructions():
    transcript = st.session_state.get("transcript")
    if transcript and transcript[0].get("role") == "system":
        transcript[0]["content"] = system_prompt()
    line = opening_line()
    chat = st.session_state.get("chat") or []
    starters = {
        OPENING,
        "Your next objective is?",
        "Where will you train?",
        "Ready when you are.",
        "Set the race on Goal. I will plan from that.",
    }
    if len(chat) == 1 and chat[0].get("role") == "assistant" and chat[0].get("content") in starters:
        chat[0]["content"] = line
    if (
        transcript
        and len(transcript) >= 2
        and transcript[1].get("role") == "assistant"
        and transcript[1].get("content") in starters
        and len(chat) == 1
    ):
        transcript[1]["content"] = line


def reset_chat():
    line = opening_line()
    st.session_state.flow = "objective-first"
    st.session_state.chat = [{"role": "assistant", "content": line}]
    st.session_state.transcript = [
        {"role": "system", "content": system_prompt()},
        {"role": "assistant", "content": line},
    ]
    st.session_state.suggestion = None


def start_over():
    """New conversation also drops the saved profile, goal, and plan."""
    clear_profile()
    clear_goal()
    clear_plan()
    for key in (
        "profile_sex",
        "profile_height",
        "profile_weight",
        "profile_age",
        "profile_days",
        "profile_location",
        "profile_location_prompted",
        "goal_discipline",
        "goal_event",
        "goal_date",
        "goal_hours",
        "goal_minutes",
        "goal_seconds",
        "goal_name",
        "goal_distance_km",
        "goal_distance_m",
        "goal_saved",
        "plan_saved",
        "track_month",
    ):
        st.session_state.pop(key, None)
    reset_chat()


st.title("Ask your Personal Coach")
st.caption("How are you?")

profile = load_profile()
if not profile_complete(profile):
    st.info(
        "Add sex, age, height, weight, training days, and your city from Profile in the sidebar.",
        title="Profile missing",
        icon=":material/person:",
    )
elif not goal_complete(load_goal()):
    st.info(
        "Add the race on Goal in the sidebar. The coach plans toward that date.",
        title="Goal missing",
        icon=":material/flag:",
    )

if st.session_state.get("flow") != "objective-first":
    reset_chat()
sync_instructions()


@st.cache_resource
def prepare_guide():
    coach.index_guide()
    return True


try:
    prepare_guide()
except Exception as error:
    st.error(str(error), title="Could not open the training guide")
    st.stop()

with st.sidebar:
    st.markdown("**Ask your Personal Coach**")
    name = athlete_name()
    if name:
        st.caption(name)
    if coach.TOKEN_PATH.exists():
        st.badge("Strava live", icon=":material/directions_run:", color="orange")
    else:
        st.badge("CSV export", icon=":material/description:", color="gray")
        st.caption("Connect the account from the terminal with --auth.")
    st.button("New conversation", type="primary", on_click=start_over, width="stretch")
    st.caption("Clears the chat, the profile, the goal, and the saved plan.")
    st.divider()
    edit_profile = pages_and_profile()

if edit_profile or (not profile_complete(profile) and not st.session_state.get("profile_location_prompted")):
    st.session_state.profile_location_prompted = True
    profile_dialog()

for message in st.session_state.chat:
    avatar = ":material/directions_run:" if message["role"] == "assistant" else ":material/person:"
    with st.chat_message(message["role"], avatar=avatar):
        if message["role"] == "assistant" and message.get("steps"):
            show_steps(message["steps"], live=False)
        st.markdown(split_plan(message["content"])[0])

prompt = st.chat_input(
    "Ask for the plan, or for a change" if goal_complete(load_goal()) else "Set the race on Goal",
    submit_mode="disable",
)

if prompt:
    st.session_state.chat.append({"role": "user", "content": prompt})
    st.session_state.transcript.append({"role": "user", "content": prompt})
    with st.chat_message("user", avatar=":material/person:"):
        st.markdown(prompt)

    steps = []
    status_box = {}

    def on_tool(name, arguments, result):
        if name == "write_plan":
            status = status_box.get("status")
            if status is not None:
                status.update(label="Writing the plan", state="running", expanded=True)
            return
        steps.append({
            "label": step_label(name, arguments),
            "detail": step_detail(name, arguments, result),
        })
        with st.status(steps[-1]["label"], type="step", state="complete"):
            st.markdown(steps[-1]["detail"])

    with st.chat_message("assistant", avatar=":material/directions_run:"):
        with st.status(":shimmer[Checking]", type="compact", expanded=True) as status:
            status_box["status"] = status
            try:
                answer = coach.run_agent(st.session_state.transcript, on_tool=on_tool)
            except Exception as error:
                answer = None
                status.update(label="The coach stopped", state="error")
                st.error(str(error), title="Could not finish the recommendation")
            else:
                status.update(
                    label=f"Checked {len(steps)} sources" if steps else "Answered",
                    state="complete",
                    expanded=False,
                )
        if answer:
            visible, _ = split_plan(answer)
            st.markdown(visible)
    if answer:
        st.session_state.chat.append({"role": "assistant", "content": answer, "steps": steps})

sessions = latest_sessions(st.session_state.chat)
saved = st.session_state.pop("plan_saved", False)
if sessions and st.button("Save plan", type="primary", key="save_plan"):
    save_plan(sessions)
    st.session_state.plan_saved = True
    st.rerun()
if saved:
    st.success("Plan saved")
