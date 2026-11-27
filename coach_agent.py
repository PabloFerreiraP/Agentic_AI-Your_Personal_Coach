"""Personal coach agent.

Same pieces as the agents notebooks: tools, JSON descriptions, a system prompt, and run_agent.
Web search is the Tavily tool from 11.3_agents_with_tools.ipynb.
"""

import json
import os
import re
import socket
import sys
import time
import webbrowser
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

import chromadb
import pandas as pd
import requests
from chromadb.utils.embedding_functions import OpenAIEmbeddingFunction
from dotenv import load_dotenv
from openai import OpenAI
from pypdf import PdfReader
from tavily import TavilyClient

_orig_getaddrinfo = socket.getaddrinfo


def _ipv4_getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):
    """This network never completes an IPv6 handshake, so Strava sits on Checking."""
    if family == socket.AF_UNSPEC:
        family = socket.AF_INET
    return _orig_getaddrinfo(host, port, family, type, proto, flags)


socket.getaddrinfo = _ipv4_getaddrinfo

load_dotenv(Path(__file__).resolve().parent / ".env")
load_dotenv(Path(__file__).resolve().parents[2] / ".env")
load_dotenv(Path(__file__).resolve().parents[2] / "agents_day3" / ".env")
client = OpenAI(timeout=120.0, max_retries=1)
MODEL = "gpt-5.4-nano"

ACTIVITIES = Path(
    r"C:\Users\pablo\Desktop\IRONHACK\Jupyter\Projects\ML\Strava"
    r"\Strava-ML-Project---Moving-Time-Prediction\activities.csv"
)
TOKEN_PATH = Path(__file__).resolve().parent / ".strava_token.json"
STRAVA_REDIRECT = "http://localhost:8765/callback"
GUIDE_PDF = Path(__file__).resolve().parent / "data" / "triathlon_readiness.pdf"
CHROMA_PATH = str(Path(__file__).resolve().parent / "chroma_db")
EMBEDDING_MODEL = "text-embedding-3-small"
GUIDE_NAME = "Etxebarria, Mujika and Pyne, Training and Competition Readiness in Triathlon (2019)"

SPORTS = {
    "Run": "Run",
    "TrailRun": "Trail run",
    "VirtualRun": "Virtual run",
    "Ride": "Ride",
    "GravelRide": "Gravel ride",
    "MountainBikeRide": "Mountain bike",
    "EBikeRide": "E-bike",
    "VirtualRide": "Virtual ride",
    "Swim": "Swim",
    "Walk": "Walk",
    "Hike": "Hike",
    "RockClimbing": "Rock climbing",
    "Kayaking": "Kayaking",
    "Canoeing": "Canoeing",
    "StandUpPaddling": "Stand-up paddle",
    "Workout": "Workout",
    "WeightTraining": "Weight training",
}
CSV_SPORTS = {
    "Carrera": "Run",
    "Bicicleta": "Ride",
    "Bicicleta virtual": "Virtual ride",
    "Natación": "Swim",
    "Caminata": "Walk",
    "Escalada": "Rock climbing",
    "Entrenamiento": "Workout",
    "Kayak": "Kayaking",
    "Piragüa": "Canoeing",
    "Senderismo": "Hike",
    "Surf de remo": "Stand-up paddle",
}
RUN_SPORTS = {"Run", "Trail run", "Virtual run"}
RIDE_SPORTS = {"Ride", "Gravel ride", "Mountain bike", "E-bike", "Virtual ride"}

MONTHS = {
    "ene": 1, "feb": 2, "mar": 3, "abr": 4, "may": 5, "jun": 6,
    "jul": 7, "ago": 8, "sep": 9, "oct": 10, "nov": 11, "dic": 12,
}

WMO = {
    0: "clear", 1: "mainly clear", 2: "partly cloudy", 3: "overcast",
    45: "fog", 48: "fog", 51: "drizzle", 53: "drizzle", 55: "drizzle",
    61: "rain", 63: "rain", 65: "heavy rain", 71: "snow", 73: "snow", 75: "snow",
    80: "showers", 81: "showers", 82: "heavy showers", 95: "thunderstorm",
}


def get_weather(city):
    """Forecast for the next 7 days: temperature, rain, wind and a short sky label."""
    search = requests.get(
        "https://geocoding-api.open-meteo.com/v1/search",
        params={"name": city, "count": 1},
        timeout=20,
    ).json()
    if not search.get("results"):
        raise ValueError(f"No city found for {city!r}")
    place = search["results"][0]
    daily = requests.get(
        "https://api.open-meteo.com/v1/forecast",
        params={
            "latitude": place["latitude"],
            "longitude": place["longitude"],
            "timezone": "auto",
            "daily": ",".join([
                "temperature_2m_max",
                "temperature_2m_min",
                "precipitation_probability_max",
                "precipitation_sum",
                "wind_speed_10m_max",
                "weather_code",
            ]),
        },
        timeout=20,
    ).json()["daily"]
    days = zip(
        daily["time"],
        daily["temperature_2m_max"],
        daily["temperature_2m_min"],
        daily["precipitation_probability_max"],
        daily["precipitation_sum"],
        daily["wind_speed_10m_max"],
        daily["weather_code"],
    )
    return {
        "city": f"{place['name']}, {place.get('country', '')}".strip(", "),
        "forecast": [
            {
                "date": day,
                "day": date.fromisoformat(day).strftime("%a %d %b"),
                "max_c": high,
                "min_c": low,
                "rain_chance": rain,
                "rain_mm": mm,
                "wind_kmh": wind,
                "sky": WMO.get(int(code), "mixed"),
            }
            for day, high, low, rain, mm, wind, code in days
        ],
    }


def current_weather(city):
    """Current temperature and sky for a city."""
    search = requests.get(
        "https://geocoding-api.open-meteo.com/v1/search",
        params={"name": city, "count": 1},
        timeout=20,
    ).json()
    if not search.get("results"):
        raise ValueError(f"No city found for {city!r}")
    place = search["results"][0]
    current = requests.get(
        "https://api.open-meteo.com/v1/forecast",
        params={
            "latitude": place["latitude"],
            "longitude": place["longitude"],
            "timezone": "auto",
            "current": "temperature_2m,weather_code",
        },
        timeout=20,
    ).json()["current"]
    return {
        "city": f"{place['name']}, {place.get('country', '')}".strip(", "),
        "temp_c": current["temperature_2m"],
        "sky": WMO.get(int(current["weather_code"]), "mixed"),
    }


def _parse_strava_date(value):
    # "25 oct 2026, 9:22:22"
    text = str(value).strip().lower()
    day_s, month_s, rest = text.split(" ", 2)
    year_s, time_s = rest.split(", ")
    return datetime(
        int(year_s), MONTHS[month_s[:3]], int(day_s),
        *map(int, time_s.split(":")),
    )


def _pace_min_per_km(moving_s, km):
    if km < 0.2 or pd.isna(moving_s):
        return None
    minutes = float(moving_s) / 60 / float(km)
    if minutes > 40:
        return None
    return round(minutes, 2)


def _median(series):
    clean = pd.to_numeric(series, errors="coerce").dropna()
    if clean.empty:
        return None
    return round(float(clean.median()), 2)


def _save_tokens(payload):
    athlete = payload.get("athlete") or {}
    TOKEN_PATH.write_text(json.dumps({
        "access_token": payload["access_token"],
        "refresh_token": payload["refresh_token"],
        "expires_at": payload["expires_at"],
        "athlete": athlete.get("firstname"),
    }), encoding="utf-8")


def _access_token():
    """Return a live Strava token, refreshing it when it is close to expiry."""
    if not TOKEN_PATH.exists():
        return None
    tokens = json.loads(TOKEN_PATH.read_text(encoding="utf-8"))
    if tokens["expires_at"] - 120 > time.time():
        return tokens["access_token"]
    client_id = os.getenv("STRAVA_CLIENT_ID")
    client_secret = os.getenv("STRAVA_CLIENT_SECRET")
    if not client_id or not client_secret:
        raise RuntimeError("The Strava token expired and STRAVA_CLIENT_ID / STRAVA_CLIENT_SECRET are missing from the .env")
    response = requests.post("https://www.strava.com/oauth/token", data={
        "client_id": client_id,
        "client_secret": client_secret,
        "grant_type": "refresh_token",
        "refresh_token": tokens["refresh_token"],
    }, timeout=20)
    response.raise_for_status()
    fresh = response.json()
    fresh["athlete"] = {"firstname": tokens.get("athlete")}
    _save_tokens(fresh)
    return fresh["access_token"]


def _strava_activities(token, after):
    rows = []
    for page in range(1, 6):
        response = requests.get(
            "https://www.strava.com/api/v3/athlete/activities",
            headers={"Authorization": f"Bearer {token}"},
            params={"after": after, "per_page": 100, "page": page},
            timeout=20,
        )
        response.raise_for_status()
        batch = response.json()
        if not batch:
            break
        rows.extend(batch)
        if len(batch) < 100:
            break
    return rows


def _frame_from_api(activities):
    records = []
    for item in activities:
        sport_code = item.get("sport_type") or item.get("type") or "Other"
        when = datetime.fromisoformat(item["start_date_local"].replace("Z", ""))
        records.append({
            "activity": item.get("name") or "",
            "when": when,
            "km": (item.get("distance") or 0) / 1000,
            "moving_s": item.get("moving_time"),
            "elev_m": item.get("total_elevation_gain"),
            "hr": item.get("average_heartrate"),
            "load": item.get("suffer_score"),
            "sport": SPORTS.get(sport_code, sport_code),
        })
    return pd.DataFrame(records)


def _frame_from_csv():
    raw = pd.read_csv(ACTIVITIES)
    return pd.DataFrame({
        "activity": raw["Nombre de la actividad"].astype(str),
        "when": raw["Fecha de la actividad"].map(_parse_strava_date),
        "km": pd.to_numeric(raw["Distancia.1"], errors="coerce") / 1000,
        "moving_s": pd.to_numeric(raw["Tiempo en movimiento"], errors="coerce"),
        "elev_m": pd.to_numeric(raw["Desnivel positivo"], errors="coerce"),
        "hr": pd.to_numeric(raw["Frecuencia cardiaca promedio"], errors="coerce"),
        "load": pd.to_numeric(raw["Carga de entrenamiento"], errors="coerce"),
        "sport": raw["Tipo de actividad"].fillna("Other").map(lambda name: CSV_SPORTS.get(name, name)),
    })


def _load_activities(days):
    token = _access_token()
    if token is None:
        frame = _frame_from_csv()
        return frame, "csv_export", "Live Strava is not connected. Run: python coach_agent.py --auth"
    after = int((datetime.now() - timedelta(days=days)).timestamp())
    activities = _strava_activities(token, after)
    if not activities:
        response = requests.get(
            "https://www.strava.com/api/v3/athlete/activities",
            headers={"Authorization": f"Bearer {token}"},
            params={"per_page": 1, "page": 1},
            timeout=20,
        )
        response.raise_for_status()
        activities = response.json()
    return _frame_from_api(activities), "strava_api", None


def recent_activities(days=60):
    """Activities in the lookback window, for matching a saved plan to Strava."""
    days = int(days)
    if days < 1 or days > 365:
        raise ValueError("days must be between 1 and 365")
    frame, source, note = _load_activities(days)
    if frame.empty:
        return {"source": source, "note": note, "activities": []}
    activities = []
    for row in frame.sort_values("when").itertuples(index=False):
        when = row.when
        if pd.isna(when):
            continue
        minutes = None if pd.isna(row.moving_s) else int(round(float(row.moving_s) / 60))
        activities.append({
            "date": when.strftime("%Y-%m-%d"),
            "sport": row.sport,
            "name": str(row.activity),
            "km": None if pd.isna(row.km) else round(float(row.km), 1),
            "minutes": minutes,
        })
    return {"source": source, "note": note, "activities": activities}


def get_strava_load(days=42):
    """Recent Strava load from the live API, or the CSV export if not connected."""
    days = int(days)
    if days < 7 or days > 365:
        raise ValueError("days must be between 7 and 365")
    frame, source, note = _load_activities(days)
    if frame.empty:
        return {"source": source, "note": note, "activities_in_window": 0, "recent": []}
    frame["pace_min_km"] = [
        _pace_min_per_km(seconds, km) for seconds, km in zip(frame["moving_s"], frame["km"])
    ]

    today = datetime.now()
    last = frame["when"].max()
    window = frame[frame["when"] >= today - pd.Timedelta(days=days)].copy()
    window = window.sort_values("when", ascending=False)

    def sport_block(name):
        part = window[window["sport"] == name]
        block = {
            "sessions": int(len(part)),
            "km": round(float(part["km"].sum()), 1),
            "elevation_m": round(float(part["elev_m"].fillna(0).sum()), 0),
            "training_load": round(float(part["load"].fillna(0).sum()), 0),
        }
        if name in RUN_SPORTS:
            block["median_pace_min_per_km"] = _median(part["pace_min_km"])
            block["median_km"] = _median(part["km"])
            block["median_hr"] = _median(part["hr"])
        elif name in RIDE_SPORTS:
            hours = part["moving_s"].fillna(0) / 3600
            speed = part["km"] / hours.replace(0, pd.NA)
            block["median_speed_kmh"] = _median(speed)
            block["median_km"] = _median(part["km"])
        elif name == "Swim":
            block["median_km"] = _median(part["km"])
        return block

    sports = sorted(window["sport"].unique())
    recent = []
    for row in window.head(8).itertuples(index=False):
        recent.append({
            "date": row.when.strftime("%Y-%m-%d"),
            "sport": row.sport,
            "name": str(row.activity)[:60],
            "km": round(float(row.km), 2) if pd.notna(row.km) else None,
            "pace_min_per_km": row.pace_min_km if row.sport in RUN_SPORTS else None,
            "elevation_m": None if pd.isna(row.elev_m) else round(float(row.elev_m), 0),
            "avg_hr": None if pd.isna(row.hr) else round(float(row.hr), 0),
        })

    result = {
        "source": source,
        "today": today.strftime("%Y-%m-%d"),
        "window_days": days,
        "activities_in_window": int(len(window)),
        "last_activity": None if pd.isna(last) else last.strftime("%Y-%m-%d"),
        "days_since_last_activity": None if pd.isna(last) else (today.date() - last.date()).days,
        "by_sport": {sport: sport_block(sport) for sport in sports},
        "recent": recent,
    }
    if note:
        result["note"] = note
    return result


def _callback_server(handler):
    """Listen on localhost for both IPv4 and IPv6, so the Strava redirect lands here."""
    class V6(HTTPServer):
        address_family = socket.AF_INET6

        def server_bind(self):
            self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
            super().server_bind()

    try:
        return V6(("::", 8765), handler)
    except OSError:
        return HTTPServer(("127.0.0.1", 8765), handler)


def chunk_pages(pages, size=200, overlap=40):
    """Same cut as 11.2_rag_chroma.ipynb: about 200 words, 40 words of overlap, page kept."""
    chunks = []
    for number, text in enumerate(pages, start=1):
        words = (text or "").split()
        if not words:
            continue
        for start in range(0, len(words), size - overlap):
            chunks.append({
                "id": f"page{number}-{start}",
                "text": " ".join(words[start:start + size]),
                "page": number,
            })
            if start + size >= len(words):
                break
    return chunks


def guide_collection():
    chromadb.api.client.SharedSystemClient.clear_system_cache()
    chroma = chromadb.PersistentClient(path=CHROMA_PATH)
    embedding_function = OpenAIEmbeddingFunction(
        model_name=EMBEDDING_MODEL,
        api_key_env_var="OPENAI_API_KEY",
    )
    return chroma.get_or_create_collection(
        "triathlon_readiness",
        embedding_function=embedding_function,
        configuration={"hnsw": {"space": "cosine"}},
    )


def index_guide():
    """Load the PDF into Chroma once. Later runs only search it."""
    if not GUIDE_PDF.exists():
        raise FileNotFoundError(f"Missing guide PDF: {GUIDE_PDF}")
    collection = guide_collection()
    if collection.count() > 0:
        print(f"Guide already indexed: {collection.count()} chunks.")
        return collection
    pages = [page.extract_text() for page in PdfReader(str(GUIDE_PDF)).pages]
    chunks = chunk_pages(pages)
    collection.upsert(
        ids=[chunk["id"] for chunk in chunks],
        documents=[chunk["text"] for chunk in chunks],
        metadatas=[{"page": chunk["page"]} for chunk in chunks],
    )
    print(f"Indexed {collection.count()} chunks from {GUIDE_PDF.name}.")
    return collection


def search_web(query):
    """Search the web with Tavily: the 3 best results with their URL. Same shape as notebook 11.3."""
    if not os.getenv("TAVILY_API_KEY"):
        raise RuntimeError(
            "TAVILY_API_KEY is missing. Add it to the Jupyter .env, the same key as notebook 11.3."
        )
    results = TavilyClient().search(query, max_results=3)["results"]
    return [
        {"title": hit["title"], "url": hit["url"], "content": (hit.get("content") or "")[:700]}
        for hit in results
    ]


def search_guide(question, k=4):
    """Return the closest passages from the triathlon guide, with page numbers."""
    k = int(k)
    if k < 1 or k > 6:
        raise ValueError("k must be between 1 and 6")
    collection = guide_collection()
    if collection.count() == 0:
        index_guide()
    result = collection.query(query_texts=[question], n_results=k)
    passages = []
    for text, meta, distance in zip(result["documents"][0], result["metadatas"][0], result["distances"][0]):
        passages.append({
            "source": GUIDE_NAME,
            "page": meta["page"],
            "score": round(1 - distance, 3),
            "text": text[:700],
        })
    return {"question": question, "passages": passages}


def authorize():
    """Open Strava once so later runs can read activities without the browser."""
    client_id = os.getenv("STRAVA_CLIENT_ID")
    client_secret = os.getenv("STRAVA_CLIENT_SECRET")
    if not client_id or not client_secret:
        print("STRAVA_CLIENT_ID and STRAVA_CLIENT_SECRET are missing from the Jupyter .env.")
        print("1. Create an app at https://www.strava.com/settings/api")
        print("2. Authorization Callback Domain: localhost")
        print("3. Add both variables to the .env and run this command again.")
        return

    caught = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            parsed = urlparse(self.path)
            if parsed.path != "/callback":
                self.send_response(404)
                self.end_headers()
                return
            query = parse_qs(parsed.query)
            if "error" in query:
                caught["error"] = query["error"][0]
            else:
                caught["code"] = query.get("code", [None])[0]
            body = "Done. You can close this tab and return to the terminal.".encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, fmt, *args):
            return

    url = (
        "https://www.strava.com/oauth/authorize"
        f"?client_id={client_id}&response_type=code&redirect_uri={quote(STRAVA_REDIRECT, safe='')}"
        "&approval_prompt=force&scope=activity:read_all"
    )
    print("A browser window will open. Allow read-only access to your activities.")
    print("Tick private activities if you want the coach to see them.")
    print(url)
    server = _callback_server(Handler)
    webbrowser.open(url)
    deadline = time.time() + 180
    while "code" not in caught and "error" not in caught and time.time() < deadline:
        server.timeout = max(1, deadline - time.time())
        server.handle_request()
    server.server_close()
    if caught.get("error"):
        raise SystemExit(f"Strava refused access: {caught['error']}")
    if not caught.get("code"):
        raise SystemExit("Strava did not return a code. The app callback domain must be localhost.")

    response = requests.post("https://www.strava.com/oauth/token", data={
        "client_id": client_id,
        "client_secret": client_secret,
        "code": caught["code"],
        "grant_type": "authorization_code",
    }, timeout=20)
    response.raise_for_status()
    payload = response.json()
    _save_tokens(payload)
    athlete = (payload.get("athlete") or {}).get("firstname") or ""
    who = f" for {athlete}" if athlete else ""
    print(f"Strava connected{who}. The next recommendations read the account live.")


TOOLS = [
    {"type": "function", "function": {
        "name": "get_weather",
        "description": "Daily forecast for the next 7 days in a city: temperature in C, "
                       "rain chance, rain mm, wind km/h and a short sky label. "
                       "Call it only after the athlete has named where they train. "
                       "Use it to swap outdoor or indoor on those dates only. "
                       "The training plan still continues through the race date.",
        "parameters": {"type": "object",
                       "properties": {"city": {"type": "string", "description": "City name, e.g. Madrid"}},
                       "required": ["city"], "additionalProperties": False},
        "strict": True}},
    {"type": "function", "function": {
        "name": "get_strava_load",
        "description": "Training load from the athlete's live Strava account: sessions and km by sport "
                       "in the last N days, typical run pace, and the 8 most recent activities. "
                       "If Strava is not connected, the result says source=csv_export. "
                       "Call it before recommending distance or pace.",
        "parameters": {"type": "object",
                       "properties": {"days": {"type": "integer", "description": "Lookback window, 7 to 365. Use 42."}},
                       "required": ["days"], "additionalProperties": False},
        "strict": True}},
    {"type": "function", "function": {
        "name": "search_guide",
        "description": "Search the triathlon training guide for a passage that supports a coaching decision: "
                       "intensity, recovery, swim/bike/run balance, strength, or taper. "
                       "Returns short excerpts and page numbers. Call it before explaining why.",
        "parameters": {"type": "object",
                       "properties": {
                           "question": {"type": "string", "description": "What you need the guide to support, in English."},
                           "k": {"type": "integer", "description": "How many passages to return. Use 3."},
                       },
                       "required": ["question", "k"], "additionalProperties": False},
        "strict": True}},
    {"type": "function", "function": {
        "name": "search_web",
        "description": "Search the web with Tavily for a weekly training-plan shape and extra practical tips "
                       "that are not in the athlete's data or the triathlon guide. "
                       "Returns a title, a url and a short excerpt. Call it once, after Strava, and cite the url. "
                       "Do not use it to look up the forecast.",
        "parameters": {"type": "object",
                       "properties": {"query": {"type": "string", "description": "A web search query in English about the workout or the recommendation."}},
                       "required": ["query"], "additionalProperties": False},
        "strict": True}},
]
FUNCTIONS = {
    "get_weather": get_weather,
    "get_strava_load": get_strava_load,
    "search_guide": search_guide,
    "search_web": search_web,
}

OPENING = "Ready when you are."

COACH = f"""You are Pablo's personal coach. Today is {date.today():%A %Y-%m-%d}.
Write every word in English, even if the user writes in another language. Keep activity titles as stored. Be short and concrete.

The sports objective is the saved goal from the Goal page, when one is included below. Never ask for the objective, the race, the discipline, the distance, the date, or the target time. Do not invent a different objective. If no saved goal is included, do not call tools. Tell the athlete to set the race on the Goal page, and stop.

Use the date on the saved goal. Count the weeks from today to that date. Do not ask for another date.

When a saved goal is included, do this in the same turn. Never answer with placeholders such as "need to check Strava".
1. Call get_strava_load with days=42.
2. Call search_guide with k=3. Ask how to build Zone 2 volume toward this saved goal: easy volume, long sessions, recovery, or balancing swim, bike and run.
3. Call search_web once. Ask for a weekly Zone 2 plan shape and extra practical tips for this saved goal. Do not look up the forecast and do not search for this athlete's personal records.
4. Write a training plan from today through the race date. Do not stop after 7 days. The forecast is not the length of the plan. Scale every km and pace from get_strava_load. A web plan's sample distances do not replace those numbers.
5. If no current location is saved and the user has not named a city, stop and ask where they will train. Do not call get_weather.

When a place is known, in this turn or a later one:
6. Call get_weather with that city. It returns about 7 days. That does not end the plan.
7. Use the forecast only on its own dates, about the next 7 days. Swap outdoor or indoor on those dates and keep the distance. Do not stop because there is no forecast for the rest of the month. Every later session is still in the plan, as the outdoor goal sport. Do not copy this week's sky, rain, wind, indoor days, or temperature onto later weeks.

If the saved goal and the place are both known, do steps 1 to 4 and then 6 and 7 before you answer.
If the user only adds the place later, answer with This week. Do not rebuild the plan and do not call search_web again.
A request to change the plan is not that case. Rebuild it.

When the athlete asks for a change, apply it and propose a new plan. This includes fewer kilometres, more kilometres, fewer sessions, more sessions, a different sport, a moved day, an easier week, or any other edit they name.
- Their words override the saved training-days count and the volume rules for this plan. Keep the override until they change it again.
- Rewrite every session from today through the race. Do not answer with only a comment.
- End with a new plan block. Describe the change in sentences. Never paste the session JSON into those sentences.
- If the athlete asks a question that is not a request for a plan or a change to it, answer the question. Do not add a plan block.
- If Strava, the guide, the web, and the weather were already called in this conversation, do not call them again. Keep the pace already returned. Change distances, days, or sports only as asked.
- Even kilometres still. Zone 2 still. Rest days still omitted.

Rules:
- Every temperature, rain, wind, km, pace and heart-rate number must come from get_weather or get_strava_load. If a date is not in the forecast, do not invent those weather numbers. Still schedule the session.
- In Why, ground the plan in search_guide. Quote the idea briefly and cite the page number. Never invent a page.
- In Extra, add one or two practical tips from search_web and put the url in parentheses. If the search fails or is empty, say what you searched and do not invent a source.
- Call search_web at most once per plan.
- Train in Zone 2 only. Every session is one continuous easy effort. No intervals, repeats, strides, hills, tempo, fartlek, or series.
- Describe each session with one even whole-kilometre distance (4, 6, 8, 10, 12, and so on) or one duration in minutes. Not a workout with parts. Round a Strava distance to the nearest even kilometre that still respects the progression limit.
- Give one easy pace for the whole run, or one easy speed for the whole ride, from get_strava_load. Call the effort Zone 2 and conversational. Do not invent a heart-rate number.
- In Plan, give the horizon in weeks from today and a normal week with exactly the saved training-days-per-week sessions. The other days are rest. Do not schedule one rest day, and do not schedule a session every day. Say how the long session or weekly volume grows. Later weeks are the outdoor goal sport. Do not plan them from this week's forecast, and do not say they follow this week's indoor days. If the horizon is longer than 4 weeks, include one easier week every third or fourth week, with the same number of sessions and shorter ones. Describe later weeks in a few sentences. Do not list a sky or a temperature for them.
- The activities you may prescribe are Run, Indoor run, Bike, Indoor bike, Swim, and Strength. Add another only when it fits the day: Walk, Hike, Row, Elliptical, or Mobility. Do not invent a sport outside that list.
- The plan block runs from today through the race date, one session on each training day, including weeks with no forecast. The forecast only changes the activity, not whether the day exists.
- Weather rules apply only to a date that is in the 7-day forecast. On one of those dates, pick the activity from that day's sky and name the sky and temperature in one short clause.
- After the last forecast date, use the outdoor activity for the goal sport: Run, Bike, or Swim. A triathlon goal uses Run. Do not schedule Indoor run or Indoor bike on those dates. Do not repeat a swim or strength day just because this week's forecast was poor. Do not mention that day's weather.
- Good weather, only inside the forecast (dry, rain chance under 60, wind at or under 40 km/h, no snow and no thunderstorm): use the outdoor version of the goal sport. A run goal becomes Run. A bike goal becomes Bike. A swim goal becomes Swim. A triathlon goal uses Run or Bike on these days.
- Poor weather, only inside the forecast (rain chance 60 or higher, heavy rain, snow, thunderstorm, or wind above 40 km/h): do not send the athlete outside. Swap Run for Indoor run and Bike for Indoor bike. If both outdoor sports are a bad idea, use Swim or Strength.
- Below 0 C, only inside the forecast: no Bike. Run only when the sky is dry and the wind is at or under 40 km/h. Otherwise Indoor run, Indoor bike, Swim, or Strength.
- Above 30 C, only inside the forecast: shorter session, or Swim or an indoor activity, plus a hydration note.
- Strength, Swim, Row, Elliptical, and Mobility are a duration in minutes. Run, Indoor run, Bike, and Indoor bike are one even kilometre distance or one duration. Still Zone 2, still one continuous effort, still no series.
- Keep the weekly volume inside what the athlete already does, unless they asked for less or more. Then scale the whole plan to that request. The activity may change with the weather. Start from the recent weekly volume. Do not jump the long session by more than about 1 km or 10 to 15 percent from one week to the next, unless they asked for a larger change. The first long session stays within about 1 km of the recent median distance for that sport, and it cannot be longer than that week's total, unless they asked to reduce it.
- For a half marathon, build the long run toward at least 16 km before the taper when the horizon allows it. For a marathon, build it toward at least 30 km.
- If the goal date is too close for the current load, say so and give the nearest plan that still fits.
- If get_strava_load returns source=csv_export, say that the load comes from an old file, not from live Strava.
- If the last activity is many days ago, start easier than the median.
- If the recent load is high (several hard sessions or a race), keep the first weeks easy.
- This week is only the forecast dates. It is not the whole plan. Assign one activity on each training day, and no more days than the saved training-days-per-week. If fewer days remain before Sunday, use only those days. Use the forecast for each of those days. Say the sky, the temperature, and why that activity fits. Leave the rest days with no session. Later weeks keep the same number of training days through the race, as the outdoor goal sport, not as a copy of this week's weather.
- Give that one distance in km, or that one duration in minutes. For Run or Indoor run, add one pace in min/km. For Bike or Indoor bike, add one speed in km/h. For Swim, Strength, Row, Elliptical, or Mobility, give only the duration.
- This is training guidance, not medical advice. Tell the athlete to stop if there is pain or dizziness.
- When the answer contains sessions, end with a plan block and no text after it. The block is every training session from today through the goal date. Stopping at the last forecast day is wrong. Each full week has exactly the profile's training days per week, unless the athlete asked for a different number. Then use their number for every full week. A partial week has only the days that remain, and never more than the number in force. Rest days are omitted. This week in the prose must match the first dates in the block, and later weeks must still be in the block. Sex, age, height, and weight may change the note on heat or recovery. They do not change how many days are in the week, unless the athlete asked for that.

```plan
[{{"date":"YYYY-MM-DD","activity":"Run","km":8,"minutes":null}}]
```

activity is Run, Indoor run, Bike, Indoor bike, Swim, Strength, Walk, Hike, Row, Elliptical, or Mobility. km is an even integer or null. minutes is an integer or null. Set exactly one of them. Use real dates. The athlete never sees this block. Do not repeat its JSON anywhere else in the answer. Do not write "(omitted)" and then the objects.

When the place is still missing, use these headings, then ask where they will train:
Objective
Recent load
Plan
Why
Extra

When the place is known, add this heading after Extra:
This week
"""


def _assistant_payload(message):
    """Plain dict, so the transcript can live in Streamlit session state."""
    payload = {"role": "assistant", "content": message.content}
    if message.tool_calls:
        payload["tool_calls"] = [
            {
                "id": call.id,
                "type": "function",
                "function": {
                    "name": call.function.name,
                    "arguments": call.function.arguments,
                },
            }
            for call in message.tool_calls
        ]
    return payload


PLAN_TOOLS = ("get_strava_load", "search_guide", "search_web")
GREETINGS = {"hi", "hello", "hey", "hola", "buenas", "hey there"}


def _tools_used(messages):
    used = set()
    for message in messages:
        if not isinstance(message, dict):
            continue
        for call in message.get("tool_calls") or []:
            used.add(call["function"]["name"])
    return used


def _latest_user_text(messages):
    for message in reversed(messages):
        if isinstance(message, dict) and message.get("role") == "user":
            return (message.get("content") or "").strip()
    return ""


def _internal_note(text):
    lowered = text.lower()
    return (
        lowered.startswith("the saved profile has")
        or lowered.startswith("the athlete asked for")
        or lowered.startswith("apply the athlete's last change")
        or lowered.startswith("the forecast covers")
    )


_EDIT = re.compile(
    r"reduc|menos|fewer|less|baja|bajar|quita|quitar|drop|cut|lower|"
    r"shorter|corto|m[aá]s\b|more|sube|aument|cambi|change|mueve|move|"
    r"swap|easier|f[aá]cil|harder|km|kil[oó]m|entrenamient|sesion|session|"
    r"descanso|rest|d[ií]as?\b|days\b",
    re.IGNORECASE,
)
_EXPLICIT_DAYS = re.compile(
    r"\b(\d+)\s*(d[ií]as|days|sessions?|sesiones|entrenamientos)\b",
    re.IGNORECASE,
)
_DAY_WORD = re.compile(
    r"entrenamient|sesion|session|d[ií]as?\b|days\b|veces|descanso",
    re.IGNORECASE,
)
_CHANGE_WORD = re.compile(
    r"reduc|menos|fewer|less|baja|bajar|quita|quitar|drop|cut|lower|"
    r"shorter|corto|m[aá]s\b|more|sube|aument|cambi",
    re.IGNORECASE,
)


def _athlete_request(messages):
    for message in reversed(messages):
        if not isinstance(message, dict) or message.get("role") != "user":
            continue
        text = (message.get("content") or "").strip()
        if text and not _internal_note(text):
            return text
    return ""


def _has_plan(messages):
    from plan_store import split_plan

    for message in messages:
        if isinstance(message, dict) and message.get("role") == "assistant":
            _, sessions = split_plan(message.get("content") or "")
            if sessions:
                return True
    return False


def _training_days(messages, profile_days):
    """Day count to enforce. None when the athlete asked to change it without naming a number."""
    chosen = profile_days
    open_change = False
    for message in messages:
        if not isinstance(message, dict) or message.get("role") != "user":
            continue
        text = (message.get("content") or "").strip()
        if not text or text.lower() in GREETINGS or _internal_note(text):
            continue
        found = list(_EXPLICIT_DAYS.finditer(text))
        if found:
            number = int(found[-1].group(1))
            if 1 <= number <= 7:
                chosen = number
                open_change = False
            continue
        if _DAY_WORD.search(text) and _CHANGE_WORD.search(text):
            open_change = True
    if open_change:
        return None
    return chosen


def _needs_rewrite(content, messages):
    from plan_store import split_plan

    _, sessions = split_plan(content)
    if sessions:
        return False
    request = _athlete_request(messages)
    if not request or request.lower() in GREETINGS or not _EDIT.search(request):
        return False
    return _has_plan(messages)


def _rewrite_note(request):
    return (
        "Apply the athlete's last change and rewrite the plan block. "
        f"Their request: {request}. "
        "Change every session from today through the race. "
        "Do not call tools. End with the plan block and no text after it."
    )


def _days_per_week_note(content, messages):
    """Ask for a rewrite when the plan block ignores the days in force."""
    from athlete import goal_complete, load_goal, load_profile, profile_complete
    from plan_store import split_plan, week_count_issues

    prose, sessions = split_plan(content)
    if not sessions and "```plan" not in (content or "").lower():
        return None
    profile = load_profile()
    if not profile_complete(profile):
        return None
    profile_days = int(profile["days_per_week"])
    days = _training_days(messages, profile_days)
    if days is None:
        return None
    race = None
    goal = load_goal()
    if goal_complete(goal):
        try:
            race = date.fromisoformat(goal["date"])
        except ValueError:
            race = None
    issues = week_count_issues(sessions, days, date.today(), race) if days is not None else []
    short = False
    if race and sessions:
        dates = []
        for item in sessions:
            try:
                dates.append(date.fromisoformat(item["date"]))
            except (TypeError, ValueError):
                continue
        if dates and max(dates) < race and (race - max(dates)).days > 6:
            short = True
    if days is None:
        if not short:
            return None
        return (
            f"The forecast covers about 7 days. The plan must continue through {race.isoformat()}. "
            "Rewrite the plan block with sessions on the training days in every week until that date. "
            "Use the forecast only to choose indoor or outdoor on the dates it includes. "
            "Do not invent the weather after that. Do not call tools."
        )
    if not issues and not short:
        return None
    if days == profile_days:
        lead = f"The saved profile has {days} training days per week. The plan block does not match that profile."
    else:
        lead = f"The athlete asked for {days} training days per week. The plan block does not match that request."
    lines = [
        lead,
        "Rewrite the whole answer. Each week below must have exactly that many sessions. "
        "Keep the sports and the distances they asked for. Do not call tools. Rest days stay out of the block.",
    ]
    if race:
        lines.append(
            f"The forecast covers about 7 days. The plan block must continue through {race.isoformat()}. "
            "Do not stop when the forecast ends. Later sessions use the outdoor activity and no invented weather."
        )
    for monday, count, target in issues:
        lines.append(f"- Week of {monday.isoformat()}: {count} sessions, must be {target}.")
    if prose:
        lines.append("The headings stay Objective, Recent load, Plan, Why, Extra, and This week when the place is known.")
    return "\n".join(lines)


def _forecast_last_day(messages):
    """Last date in a forecast already stored in the transcript."""
    last = None
    for message in messages or []:
        if not isinstance(message, dict) or message.get("role") != "tool":
            continue
        try:
            data = json.loads(message.get("content") or "")
        except (TypeError, json.JSONDecodeError):
            continue
        if not isinstance(data, dict):
            continue
        for day in data.get("forecast") or []:
            if not isinstance(day, dict):
                continue
            try:
                found = date.fromisoformat(day.get("date"))
            except (TypeError, ValueError):
                continue
            if last is None or found > last:
                last = found
    return last


def _outdoor_after_forecast(sessions, last_forecast, outdoor):
    """After the 7-day forecast, sessions are the outdoor goal sport, not this week's weather."""
    if last_forecast is None or outdoor not in {"Run", "Bike", "Swim"}:
        return
    for item in sessions:
        try:
            day = date.fromisoformat(item["date"])
        except (TypeError, ValueError, KeyError):
            continue
        if day <= last_forecast or item.get("activity") == outdoor:
            continue
        item["activity"] = outdoor
        if outdoor == "Swim":
            item["km"] = None
            item["minutes"] = item.get("minutes") or 30
        elif item.get("km") is None:
            item["km"] = 4
            item["minutes"] = None


def _session_key(item):
    return (item.get("date"), item.get("activity"), item.get("km"), item.get("minutes"))


def _fit_answer_days(content, messages):
    """Rewrite the hidden plan so each week has the profile's training days."""
    from athlete import goal_complete, load_goal, load_profile, profile_complete
    from plan_store import fit_training_days, split_plan

    visible, sessions = split_plan(content)
    if not sessions:
        return content
    profile = load_profile()
    goal = load_goal()
    race = None
    if goal_complete(goal):
        try:
            race = date.fromisoformat(goal["date"])
        except ValueError:
            race = None
    discipline = (goal.get("discipline") if isinstance(goal, dict) else None) or "Run"
    default = {"Run": "Run", "Bike": "Bike", "Swim": "Swim", "Triathlon": "Run"}.get(discipline, "Run")
    fitted = [dict(item) for item in sessions]
    if profile_complete(profile):
        days = _training_days(messages, int(profile["days_per_week"]))
        if days is not None:
            fitted = fit_training_days(fitted, days, date.today(), race, default)
    _outdoor_after_forecast(fitted, _forecast_last_day(messages), default)
    if [_session_key(item) for item in fitted] == [_session_key(item) for item in sessions]:
        return content
    block = json.dumps(fitted, ensure_ascii=False)
    return visible.rstrip() + f"\n\n```plan\n{block}\n```"


def _record_tool_calls(messages, calls, on_tool):
    """Run tools here, so the model is not asked once per tool before it can write."""
    tool_calls = []
    results = []
    for name, arguments in calls:
        try:
            result = FUNCTIONS[name](**arguments)
        except Exception as error:
            result = f"Error: {error}"
        if on_tool:
            on_tool(name, arguments, result)
        call_id = f"call_{name}"
        tool_calls.append({
            "id": call_id,
            "type": "function",
            "function": {"name": name, "arguments": json.dumps(arguments)},
        })
        results.append({
            "role": "tool",
            "tool_call_id": call_id,
            "content": json.dumps(result, default=str),
        })
    messages.append({"role": "assistant", "content": "", "tool_calls": tool_calls})
    messages.extend(results)


def _gather_plan_tools(messages, on_tool):
    """Strava, the guide, the web, and the forecast, before the plan is written."""
    from athlete import format_goal, goal_complete, load_goal, load_profile, profile_complete

    user_text = _latest_user_text(messages).lower()
    if not user_text or user_text in GREETINGS or _internal_note(user_text):
        return
    if _EDIT.search(user_text) and _has_plan(messages):
        return
    system = next(
        (message.get("content") or "" for message in messages
         if isinstance(message, dict) and message.get("role") == "system"),
        "",
    )
    if "Saved goal:" not in system:
        return
    goal = load_goal()
    if not goal_complete(goal):
        return
    used = _tools_used(messages)
    label = format_goal(goal)
    calls = []
    if "get_strava_load" not in used:
        calls.append(("get_strava_load", {"days": 42}))
    if "search_guide" not in used:
        calls.append(("search_guide", {
            "question": (
                f"How to build Zone 2 volume toward {label}: "
                "easy volume, long sessions, recovery, and balancing sports."
            ),
            "k": 3,
        }))
    if "search_web" not in used:
        calls.append(("search_web", {
            "query": f"weekly Zone 2 training plan shape and practical tips for {label}",
        }))
    profile = load_profile()
    if "get_weather" not in used and profile_complete(profile):
        calls.append(("get_weather", {"city": profile["location"].strip()}))
    if calls:
        _record_tool_calls(messages, calls, on_tool)


def run_agent(messages, max_steps=10, on_tool=None):
    """Agent loop. `on_tool(name, arguments, result)` runs after each tool, for the terminal or Streamlit."""
    asked_rewrite = False
    announced_write = False
    _gather_plan_tools(messages, on_tool)
    for step in range(1, max_steps + 1):
        used = _tools_used(messages)
        user_text = _latest_user_text(messages).lower()
        system = next(
            (message.get("content") or "" for message in messages
             if isinstance(message, dict) and message.get("role") == "system"),
            "",
        )
        missing = [name for name in PLAN_TOOLS if name not in used]
        editing = bool(_EDIT.search(user_text)) and _has_plan(messages)
        if _internal_note(user_text) or editing or not missing:
            tool_choice = "none"
        elif "Saved goal:" in system and user_text and user_text not in GREETINGS and missing:
            tool_choice = {"type": "function", "function": {"name": missing[0]}}
        else:
            tool_choice = "auto"
        if on_tool and not announced_write and tool_choice == "none" and not _internal_note(user_text):
            announced_write = True
            on_tool("write_plan", {}, "Writing the plan through the race date.")
        response = client.chat.completions.create(
            model=MODEL, messages=messages, tools=TOOLS, tool_choice=tool_choice,
        )
        message = response.choices[0].message
        if not message.tool_calls:
            content = message.content or ""
            if not asked_rewrite and _needs_rewrite(content, messages):
                asked_rewrite = True
                messages.append({"role": "assistant", "content": content})
                messages.append({"role": "user", "content": _rewrite_note(_athlete_request(messages))})
                continue
            content = _fit_answer_days(content, messages)
            messages.append({"role": "assistant", "content": content})
            return content
        messages.append(_assistant_payload(message))
        for call in message.tool_calls:
            arguments = json.loads(call.function.arguments)
            try:
                result = FUNCTIONS[call.function.name](**arguments)
            except Exception as error:
                result = f"Error: {error}"
            if on_tool:
                on_tool(call.function.name, arguments, result)
            else:
                print(f"  step {step}: {call.function.name}({arguments}) -> {str(result)[:180]}")
            messages.append({
                "role": "tool",
                "tool_call_id": call.id,
                "content": json.dumps(result, default=str),
            })
    return "Stopped: too many steps."


def chat():
    index_guide()
    print("Personal coach. Type 'quit' to stop.")
    if TOKEN_PATH.exists():
        print("Strava: connected. Activities are read live.\n")
    else:
        print("Strava: not connected. Using the exported CSV.")
        print("To read the account live: python coach_agent.py --auth\n")
    from athlete import opening_line, system_prompt

    line = opening_line()
    messages = [
        {"role": "system", "content": system_prompt()},
        {"role": "assistant", "content": line},
    ]
    print(f"\nCoach:\n{line}\n")
    while True:
        user = input("You: ").strip()
        if user.lower() in {"salir", "quit", "exit"}:
            break
        if not user:
            continue
        messages.append({"role": "user", "content": user})
        answer = run_agent(messages)
        print(f"\nCoach:\n{answer}\n")


if __name__ == "__main__":
    if "--auth" in sys.argv:
        authorize()
    elif "--index" in sys.argv:
        index_guide()
    else:
        chat()
