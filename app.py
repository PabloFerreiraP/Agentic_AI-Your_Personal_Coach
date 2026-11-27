"""Personal coach in the browser.

    streamlit run app.py

Coach chat on the first page, the saved plan on Tracking.
The look follows Strava: orange, a light gray page, and white cards.
"""

import streamlit as st

st.set_page_config(page_title="Ask your Personal Coach", page_icon=":material/directions_run:", layout="centered")

page = st.navigation(
    [
        st.Page("app_pages/coach.py", title="Coach", icon=":material/directions_run:", default=True),
        st.Page("app_pages/tracking.py", title="Tracking", icon=":material/calendar_month:"),
        st.Page("app_pages/goal.py", title="Goal", icon=":material/flag:"),
    ],
    position="hidden",
)
page.run()
