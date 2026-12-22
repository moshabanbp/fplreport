def get_bootstrap_data():
    url = "https://fantasy.premierleague.com/api/bootstrap-static/"
    res = requests.get(url, headers=HEADERS, timeout=20)
    res.raise_for_status()
    data = res.json()

    events = data["events"]
    recent_flags = [
        (e["id"], e.get("finished"), e.get("data_checked"))
        for e in events
        if e["id"] >= 14
    ]
    print("Recent GW flags (id, finished, data_checked):", recent_flags)

    completed_gws = [e["id"] for e in events if e.get("finished") and e.get("data_checked")]
    latest_completed_gw = max(completed_gws) if completed_gws else 0

    players = {p["id"]: p["web_name"] for p in data["elements"]}
    return latest_completed_gw, players
