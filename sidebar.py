"""Sidebar pages and the athlete profile. The saved weight lives here."""

import json
from urllib.request import urlopen

import streamlit as st

from athlete import load_profile, profile_complete, save_profile


@st.cache_data(ttl=3600)
def city_from_network():
    """City reported for this network's public address. Empty when the lookup fails."""
    try:
        with urlopen("https://ipwho.is/", timeout=4) as response:
            data = json.loads(response.read().decode("utf-8"))
    except (OSError, json.JSONDecodeError, TimeoutError):
        return ""
    if not data.get("success"):
        return ""
    city = data.get("city")
    return city.strip() if isinstance(city, str) else ""


def page_links():
    st.page_link(
        "app_pages/coach.py",
        label="Coach",
        icon=":material/directions_run:",
        width="stretch",
    )
    st.page_link(
        "app_pages/tracking.py",
        label="Tracking",
        icon=":material/calendar_month:",
        width="stretch",
    )
    st.page_link(
        "app_pages/goal.py",
        label="Goal",
        icon=":material/flag:",
        width="stretch",
    )


@st.dialog("Athlete profile", icon=":material/person:")
def profile_dialog():
    saved = load_profile()
    st.caption("The coach uses this on every plan, including the weight saved here.")
    with st.form("athlete_profile", clear_on_submit=False):
        sex_kwargs = {"width": "stretch", "key": "profile_sex"}
        if "profile_sex" not in st.session_state and saved.get("sex") in {"Female", "Male"}:
            sex_kwargs["default"] = saved["sex"]
        sex = st.segmented_control("Sex", ["Female", "Male"], **sex_kwargs)

        height_kwargs = {
            "min_value": 120,
            "max_value": 230,
            "step": 1,
            "placeholder": "cm",
            "icon": ":material/height:",
            "key": "profile_height",
        }
        if "profile_height" not in st.session_state:
            height_kwargs["value"] = saved.get("height_cm")
        height = st.number_input("Height (cm)", **height_kwargs)

        weight_kwargs = {
            "min_value": 30.0,
            "max_value": 250.0,
            "step": 0.1,
            "format": "%0.1f",
            "placeholder": "kg",
            "icon": ":material/monitor_weight:",
            "key": "profile_weight",
        }
        if "profile_weight" not in st.session_state:
            stored_weight = saved.get("weight_kg")
            weight_kwargs["value"] = None if stored_weight is None else float(stored_weight)
        weight = st.number_input("Weight (kg)", **weight_kwargs)

        age_kwargs = {
            "min_value": 14,
            "max_value": 90,
            "step": 1,
            "placeholder": "years",
            "icon": ":material/cake:",
            "key": "profile_age",
        }
        if "profile_age" not in st.session_state:
            age_kwargs["value"] = saved.get("age")
        age = st.number_input("Age", **age_kwargs)

        days_kwargs = {
            "min_value": 1,
            "max_value": 7,
            "step": 1,
            "placeholder": "days",
            "icon": ":material/calendar_month:",
            "key": "profile_days",
        }
        if "profile_days" not in st.session_state:
            days_kwargs["value"] = saved.get("days_per_week")
        days = st.number_input("Training days per week", **days_kwargs)

        suggested = city_from_network()
        location_kwargs = {
            "placeholder": "City",
            "icon": ":material/location_on:",
            "key": "profile_location",
        }
        if "profile_location" not in st.session_state:
            location_kwargs["value"] = (saved.get("location") or suggested or "")
        location = st.text_input("Current location", **location_kwargs)
        if suggested and not (saved.get("location") or "").strip():
            st.caption("Suggested from your network address. Change the city if it is wrong.")

        submitted = st.form_submit_button("Save profile", type="primary", width="stretch")

    if submitted:
        profile = {
            "sex": sex,
            "height_cm": None if height is None else int(height),
            "weight_kg": None if weight is None else round(float(weight), 1),
            "age": None if age is None else int(age),
            "days_per_week": None if days is None else int(days),
            "location": (location or "").strip(),
        }
        if not profile_complete(profile):
            st.warning(
                "Choose sex, height, weight, age, training days, and a city.",
                title="Profile incomplete",
            )
            return
        save_profile(profile)
        st.rerun()


def temp_face(temp_c):
    """Cold, comfortable, or hot, as a face."""
    if temp_c < 12:
        return "🥶"
    if temp_c < 25:
        return "😊"
    return "🥵"


SKY_EMOJI = {
    "clear": "☀️",
    "mainly clear": "🌤️",
    "partly cloudy": "⛅",
    "overcast": "☁️",
    "fog": "🌫️",
    "drizzle": "🌦️",
    "rain": "🌧️",
    "heavy rain": "🌧️",
    "snow": "❄️",
    "showers": "🌦️",
    "heavy showers": "🌧️",
    "thunderstorm": "⛈️",
    "mixed": "🌥️",
}


@st.cache_data(ttl=600, show_spinner=False)
def sidebar_weather(city):
    import coach_agent as coach
    return coach.current_weather(city)


def pages_and_profile():
    """Page links, then the weather and the profile block."""
    page_links()
    st.divider()
    profile = load_profile()
    place = (profile.get("location") or "").strip()
    if place:
        try:
            now = sidebar_weather(place)
        except (OSError, ValueError, KeyError):
            st.caption(f"No weather for {place}")
        else:
            sky = now["sky"]
            temp = round(now["temp_c"])
            city = place.title()
            st.markdown(f"**Current Weather in {city}**")
            st.markdown(
                f"{temp} degrees {temp_face(temp)}, {sky.capitalize()} {SKY_EMOJI.get(sky, '🌥️')}"
            )
        st.divider()
    st.markdown("**Profile**")
    if profile_complete(profile):
        st.caption(
            f"{profile['sex']} · {int(profile['age'])} yr · {int(profile['height_cm'])} cm · "
            f"{float(profile['weight_kg']):g} kg · {int(profile['days_per_week'])} days/week · "
            f"{profile['location'].strip()}"
        )
    else:
        st.caption("Sex, age, height, weight, training days, and city.")
    return st.button(
        "Edit profile" if profile_complete(profile) else "Add profile",
        width="stretch",
    )
