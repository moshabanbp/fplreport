import os
import json
import time
import requests
from google import genai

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
    res = requests.get(url, headers=HEADERS, timeout=20)
    res.raise_for_status()
    data = res.json()

    events = data["events"]
    current_gw = next((e["id"] for e in events if e["is_current"]), None)
    if not current_gw:
        finished = [e["id"] for e in events if e["finished"]]
        current_gw = finished[-1] if finished else 1

    players = {p["id"]: p["web_name"] for p in data["elements"]}
    return current_gw, players


def get_live_points(gw):
    url = f"https://fantasy.premierleague.com/api/event/{gw}/live/"
    res = requests.get(url, headers=HEADERS, timeout=20)
    res.raise_for_status()
    return {el["id"]: el["stats"]["total_points"] for el in res.json()["elements"]}


def get_league_standings():
    url = f"https://fantasy.premierleague.com/api/leagues-classic/{LEAGUE_ID}/standings/"
    res = requests.get(url, headers=HEADERS, timeout=20)
    res.raise_for_status()
    return res.json()["standings"]["results"]


def get_manager_gw_details(entry_id, gw, players_map, live_points):
    url = f"https://fantasy.premierleague.com/api/entry/{entry_id}/event/{gw}/picks/"
    res = requests.get(url, headers=HEADERS, timeout=20)
    if res.status_code != 200:
        return {}
    data = res.json()

    picks = data.get("picks", [])
    active_chip = data.get("active_chip")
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
    print("Fetching FPL API data...")
    gw, players_map = get_bootstrap_data()
    live_points = get_live_points(gw)
    standings = get_league_standings()

    report_data = {
        "gameweek": gw,
        "total_managers_in_league": len(standings),
        "managers": [],
    }

    for row in standings:
        entry_id = row["entry"]
        alias = TARGET_MANAGERS.get(entry_id)

        if alias:
            details = get_manager_gw_details(entry_id, gw, players_map, live_points)
            rank_change = row["last_rank"] - row["rank"]
            report_data["managers"].append({
                "nickname": alias,
                "current_rank": row["rank"],
                "last_rank": row["last_rank"],
                "rank_change": rank_change,
                "gw_points": row["event_total"],
                "total_points": row["total"],
                "details": details,
            })

    print(f"Fetched data for Gameweek {gw} ({len(report_data['managers'])} managers).")
    return gw, report_data


def generate_gemini_report(gw, payload):
    print("Generating report with Gemini...")
    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])

    prompt = f"""
تو نویسنده‌ی طنزپرداز، صمیمی و فوتبالی گزارش هفتگی یک لیگ فانتزی لیگ برتر انگلیس بین رفقا هستی.
داده‌های JSON زیر مربوط به هفته‌ی {gw} این لیگ ۱۶ نفره است که فقط ۹ نفر کلیدی در آن لیست شده‌اند.

قوانین و لحن نوشتن (بسیار مهم):
1. کل خروجی باید به زبان فارسی محاوره‌ای، دوستانه، کل‌کل‌دار، فوتبالی و با ایموجی‌های مناسب (⚽️ 👑 👏 🍺 😱 😔 📉 🐐 💩) نوشته شود.
2. شروع گزارش: «درود خدمت داداشای فانتزی‌باز، هفته‌ی {gw} هم تموم شد ⚽️» و اشاره کوتاه به وضعیت کلی هفته (مثلاً پرگل بودن هفته یا هفته فاجعه و امتیازات).
3. اسامی افراد را فقط و فقط با لقب‌های مشخص‌شده صدا بزن و هرگز نام واقعی یا نام تیم انگلیسی را نیاور:
   - ایجنت (بدون فامیل)
   - مهران
   - کارون
   - برای مالک تیم Bozkesh از القابی مثل «بزهای مجاری»، «بزکش» یا «بزها» استفاده کن (هرگز نگو «من» یا «خودم»).
   - خانی
   - امیرطاها
   - دکی
   - میدی
   - حمینی یا امین آقا حسینی
4. در بندهای شماره‌گذاری شده (۱ تا ۷ یا ۸)، عملکرد این ۹ نفر را تحلیل کن:
   - حتماً بهترین مربی هفته (بیشترین امتیاز هفته بین این ۹ نفر) را با تاج 👑 معرفی کن.
   - حتماً به کاپیتان‌ها، امتیاز کاپیتان، چیپ‌های فعال‌شده (مثل freehit یا wildcard)، منفی خوردن (hit_cost) و مخصوصاً **نیمکت‌سوزی‌ها** (وقتی bench_points بالاست یا بازیکن خوبی روی نیمکت امتیاز آورده) اشاره کن و شوخی کن.
   - صعود و سقوط در جدول کل ۱۶ نفره را دقیق بگو.
   - درباره وضعیت حمینی در قعر جدول طبق معمول یک شوخی دوستانه بکن.
5. خروجی فقط متن نهایی گزارش فارسی باشد و هیچ توضیح اضافه‌ای قبل یا بعدش ننویس.

داده‌های هفته {gw}:
{json.dumps(payload, ensure_ascii=False, indent=2)}
"""

    models_to_try = ["gemini-3.5-flash-lite", "gemini-3.5-flash", "gemini-3-flash-preview"]
    last_error = None

    for model_name in models_to_try:
        for attempt in range(3):
            try:
                print(f"Trying {model_name} (attempt {attempt + 1}/3)...")
                response = client.models.generate_content(
                    model=model_name,
                    contents=prompt,
                )
                return response.text
            except Exception as e:
                last_error = e
                print(f"{model_name} failed: {e}")
                if "503" in str(e) or "UNAVAILABLE" in str(e):
                    time.sleep(5 * (attempt + 1))
                else:
                    break

    raise RuntimeError(f"All Gemini models failed. Last error: {last_error}")


def send_to_telegram(text):
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        raise RuntimeError("Missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID secret.")

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": text[:4096],
    }
    res = requests.post(url, json=payload, timeout=20)
    print("Telegram send status:", res.status_code, res.text)
    res.raise_for_status()


if __name__ == "__main__":
    gw, data = build_summary_payload()
    report = generate_gemini_report(gw, data)
    print("\n================ FINAL REPORT ================\n")
    print(report)
    print("\n==============================================\n")
    send_to_telegram(report)
