import os
import json
import requests
from google import genai

# --- League & Target Managers Configuration ---
LEAGUE_ID = 19773

TARGET_MANAGERS = {
    509678: "ایجنت",
    2276195: "مهران",
    1971117: "کارون",
    96299: "بزهای مجاری (یا بزکش / بزها)",
    1962491: "خانی",
    2097389: "امیرطاها",
    1993437: "دکی",
    134638: "میدی",
    6074100: "حمینی (یا امین آقا حسینی)",
}

HEADERS = {"User-Agent": "Mozilla/5.0"}


def get_bootstrap_data():
    url = "https://fantasy.premierleague.com/api/bootstrap-static/"
    res = requests.get(url, headers=HEADERS).json()

    # Find the current or latest finished Gameweek
    events = res["events"]
    current_gw = next((e["id"] for e in events if e["is_current"]), None)
    if not current_gw:
        finished = [e["id"] for e in events if e["finished"]]
        current_gw = finished[-1] if finished else 1

    # Map player IDs to their web names
    players = {p["id"]: p["web_name"] for p in res["elements"]}
    return current_gw, players


def get_live_points(gw):
    url = f"https://fantasy.premierleague.com/api/event/{gw}/live/"
    res = requests.get(url, headers=HEADERS).json()
    return {el["id"]: el["stats"]["total_points"] for el in res["elements"]}


def get_league_standings():
    url = f"https://fantasy.premierleague.com/api/leagues-classic/{LEAGUE_ID}/standings/"
    res = requests.get(url, headers=HEADERS).json()
    return res["standings"]["results"]


def get_manager_gw_details(entry_id, gw, players_map, live_points):
    url = f"https://fantasy.premierleague.com/api/entry/{entry_id}/event/{gw}/picks/"
    res = requests.get(url, headers=HEADERS)
    if res.status_code != 200:
        return {}
    data = res.json()

    picks = data.get("picks", [])
    active_chip = data.get("active_chip")  # wildcard, freehit, bboost, 3xc, or None
    entry_history = data.get("entry_history", {})
    bench_points = entry_history.get("points_on_bench", 0)
    transfers_cost = entry_history.get("event_transfers_cost", 0)

    captain_name = ""
    captain_pts = 0
    starting_11 = []
    bench_players = []

    for p in picks:
        pid = p["element"]
        name = players_map.get(pid, "Unknown")
        raw_pts = live_points.get(pid, 0)
        mult = p["multiplier"]

        if p["is_captain"]:
            captain_name = name
            captain_pts = raw_pts * mult

        if p["position"] <= 11:
            starting_11.append({"name": name, "pts": raw_pts * mult})
        else:
            bench_players.append({"name": name, "pts": raw_pts})

    best_starter = max(starting_11, key=lambda x: x["pts"]) if starting_11 else None
    best_bench = max(bench_players, key=lambda x: x["pts"]) if bench_players else None

    return {
        "active_chip": active_chip,
        "bench_points": bench_points,
        "hit_cost": transfers_cost,
        "captain": f"{captain_name} ({captain_pts} pts)",
        "best_starter": f"{best_starter['name']} ({best_starter['pts']} pts)" if best_starter else "",
        "best_bench_player": f"{best_bench['name']} ({best_bench['pts']} pts)" if best_bench else "",
    }


def build_summary_payload():
    gw, players_map = get_bootstrap_data()
    live_points
