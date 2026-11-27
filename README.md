# Ask your Personal Coach

A personal coach that builds a training plan from your race goal, Strava load, and the next 7 days of weather, then tracks it on a calendar through race day.

## Pages

- **Coach.** Ask for a plan or for a change. Saving stores the new block.
- **Tracking.** Calendar of the saved plan. Days with a Strava workout are marked, and a bar shows the weeks until the race.
- **Goal.** One race: discipline, distance, date, and target time.

The profile (sex, age, height, weight, training days per week, and city) lives in the sidebar. The coach uses that training-day count for every full week. The forecast only changes indoor or outdoor activity on the next 7 days. Later weeks stay the outdoor goal sport.

## Run

```bash
pip install -r requirements.txt
copy .env.example .env
streamlit run app.py
```

Open http://localhost:8501.

## Keys

Put these in `.env`. Do not commit that file.

- `OPENAI_API_KEY` for the coach and the guide search
- `TAVILY_API_KEY` for the one web search on each new plan
- `STRAVA_CLIENT_ID` and `STRAVA_CLIENT_SECRET` to read activities live

Connect Strava once:

```bash
python coach_agent.py --auth
```

That writes `.strava_token.json` on this machine. It is gitignored. Without it, the coach can fall back to a local Strava CSV export.

The training guide is a local PDF, `data/triathlon_readiness.pdf`. It is not in this repository. Place the file there before the first plan. The app indexes it into `chroma_db/`, which is also gitignored.
