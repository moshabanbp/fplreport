import json
import os
import time
import requests
from google import genai

LEAGUE_ID = 19773
STATE_FILE = "last_reported_gw.txt"
MAJOR_BENCH_MISS_THRESHOLD = 10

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


def get_last_reported_gw():
    if not os.path.exists(STATE_FILE):
        return 0
    with open(STATE_FILE, "r", encoding="utf-8") as f:
        content = f.read().strip()
        return int(content) if content.isdigit() else 0


def save_last_reported_gw(gw):
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        f.write(str(gw))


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

    # Only consider Gameweeks that are both finished AND data_checked (autosubs + bonus finalized)
    completed_gws = [e["id"] for e in events if e.get("finished") and e.get("data_checked")]
    latest_completed_gw = max(completed_gws) if completed_gws else 0

    players = {p["id"]: p["web_name"] for p in data["elements"]}
    return latest_completed_gw, players


def get_live_points(gw):
    url = f"https://fantasy.premierleague.com/api/event/{gw}/live/"
    res = requests.get(url, headers=HEADERS, timeout=20)
    res.raise_for_status()
    return {el["id"]: el["stats"]["total_points"] for el in res.json()["elements"]}


def get_league_standings():
    standings = []
    page = 1
    while True:
        url = f"https://fantasy.premierleague.com/api/leagues-classic/{LEAGUE_ID}/standings/?page_standings={page}"
        res = requests.get(url, headers=HEADERS, timeout=20)
        res.raise_for_status()
        payload = res.json()["standings"]
        standings.extend(payload.get("results", []))
        if not payload.get("has_next"):
            break
        page += 1
    return standings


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
    major_bench_misses = []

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
            if raw_pts >= MAJOR_BENCH_MISS_THRESHOLD:
                major_bench_misses.append({"name": name, "pts": raw_pts})

    best_starter = max(starting_11, key=lambda x: x["pts"]) if starting_11 else None

    return {
        "active_chip": active_chip,
        "eligible_for_motw": active_chip is None,
        "bench_points": bench_points,
        "hit_cost": transfers_cost,
        "captain": f"{captain_name} ({captain_pts} pts)",
        "best_starter": f"{best_starter['name']} ({best_starter['pts']} pts)" if best_starter else "",
        "bench_players": [f"{b['name']} ({b['pts']} pts)" for b in bench_players],
        "major_bench_misses": [f"{b['name']} ({b['pts']} pts)" for b in major_bench_misses],
    }


def build_summary_payload(gw, players_map):
    print(f"Fetching FPL API data for Gameweek {gw}...")
    live_points = get_live_points(gw)
    standings = get_league_standings()

    managers_list = []

    for row in standings:
        entry_id = row["entry"]
        alias = TARGET_MANAGERS.get(entry_id)

        if alias:
            details = get_manager_gw_details(entry_id, gw, players_map, live_points)
            rank_change = row["last_rank"] - row["rank"]
            hit_cost = details.get("hit_cost", 0)
            net_gw_points = row["event_total"] - hit_cost

            managers_list.append({
                "nickname": alias,
                "current_rank": row["rank"],
                "last_rank": row["last_rank"],
                "rank_change": rank_change,
                "gross_gw_points": row["event_total"],
                "hit_cost": hit_cost,
                "net_gw_points": net_gw_points,
                "total_points": row["total"],
                "details": details,
            })

    eligible = [m for m in managers_list if m["details"].get("eligible_for_motw")]
    motw_winner = max(eligible, key=lambda m: m["net_gw_points"]) if eligible else None

    report_data = {
        "gameweek": gw,
        "total_managers_in_league": len(standings),
        "official_manager_of_the_week": {
            "nickname": motw_winner["nickname"],
            "net_gw_points": motw_winner["net_gw_points"],
        } if motw_winner else None,
        "managers": managers_list,
    }

    print(f"Fetched data for Gameweek {gw} ({len(managers_list)} managers).")
    return report_data


def _discover_fallback_models(client):
    discovered = []
    try:
        for m in client.models.list():
            name = getattr(m, "name", "") or ""
            short_name = name.removeprefix("models/")
            if "gemini" in short_name and "flash" in short_name and "embedding" not in short_name:
                discovered.append(short_name)
    except Exception as e:
        print(f"Model discovery skipped: {e}")
    return discovered


def generate_gemini_report(gw, payload):
    print("Generating report with Gemini...")
    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])

    prompt = f"""
تو نویسنده‌ی طنزپرداز، صمیمی و فوتبالی گزارش هفتگی یک لیگ فانتزی لیگ برتر انگلیس بین رفقا هستی.
داده‌های JSON زیر مربوط به هفته‌ی {gw} این لیگ ۱۶ نفره است که فقط ۹ نفر کلیدی در آن لیست شده‌اند.

قوانین و لحن نوشتن (بسیار مهم):
1. کل خروجی باید به زبان فارسی محاوره‌ای تهرانی، دوستانه، کل‌کل‌دار، فوتبالی و با ایموجی‌های مناسب (⚽️ 👑 👏 🍺 😱 😔 📉 🐐 💩 🔥 😝) نوشته شود. از عبارات رسمی و خشک مثل «از لحاظ فوتبالی» یا «تغییری در جایگاهش ایجاد نشد» پرهیز کن و مثل یک رفیق توی گروه تلگرام بنویس (مثلاً: داداشای گلم، هفته‌ی تپلی بود، نفسش اومده پشت گردنش، خفتشون کنه و...).
2. **شروع خلاقانه و غیرتکراری:** هرگز از یک جمله کلیشه‌ای و تکراری برای شروع استفاده نکن! هر هفته با یک شروع تازه، بامزه و خلاقانه متناسب با حال‌وهوای امتیازات همین هفته‌ی {gw} گزارش را باز کن و اشاره کن که جدول رو در بالا می‌بینند.
3. **قانون طلایی مربی هفته (MOTW):** مربی هفته فقط و فقط کسی است که از **هیچ چیپی استفاده نکرده باشد** (`eligible_for_motw: true`) و بیشترین امتیاز خالص (`net_gw_points`) را آورده باشد. برنده قطعی در فیلد `official_manager_of_the_week` مشخص شده است؛ حتماً تاج 👑 را به او بده. اگر کسی با استفاده از چیپ (مثل بنچ‌بوست یا فری‌هیت) امتیاز بیشتری گرفته، صراحتاً بهش تذکر بده که چون چیپ زده مربی هفته حساب نمیشه!
4. **املای اجباری اسامی بازیکنان:**
  - نام بازیکن استون‌ویلا (Rogers) را حتماً به صورت «راجرز» بنویس.
  - نام مهاجم منچسترسیتی (Haaland) را حتماً به صورت «هالند» بنویس.
5. اسامی اعضای لیگ را فقط و فقط با لقب‌های مشخص‌شده صدا بزن و هرگز نام واقعی یا نام تیم انگلیسی را نیاور:
  - ایجنت (بدون فامیل)
  - مهران
  - کارون
  - برای مالک تیم Bozkesh از القابی مثل «بزهای مجاری»، «بزکش» یا «بزها» استفاده کن (هرگز نگو «من» یا «خودم»؛ می‌توانی با لحن خودتخریبی طنز درباره‌اش بنویسی).
  - خانی
  - امیرطاها
  - دکی
  - میدی
  - حمینی یا امین آقا حسینی
6. در بندهای شماره‌گذاری شده، عملکرد این ۹ نفر را تحلیل کن:
  - به کاپیتان‌ها، امتیاز کاپیتان، چیپ‌های فعال‌شده، منفی خوردن (`hit_cost`) و صعود و سقوط در جدول کل ۱۶ نفره اشاره کن و کل‌کل کن.
  - **قانون نیمکت (بسیار مهم):** روی نیمکتِ بچه‌ها زیاد مانور نده و نیمکت‌سوزی‌های معمولی یا امتیازهای کم روی نیمکت را اصلاً بزرگ نکن. فقط اگر یک سوتی/حسرت خیلی بزرگ روی نیمکت رخ داده (مهره‌ی شاخص/پرامتیاز و حداقل {MAJOR_BENCH_MISS_THRESHOLD} امتیاز روی نیمکت که در فیلد `major_bench_misses` آمده)، آن را تیکه و کل‌کل کن؛ در غیر این صورت نیمکت را رد شو.
  - درباره وضعیت حمینی در قعر جدول طبق معمول یک شوخی دوستانه بکن.
7. خروجی فقط متن نهایی گزارش فارسی باشد و هیچ توضیح اضافه‌ای قبل یا بعدش ننویس.

داده‌های هفته {gw}:
{json.dumps(payload, ensure_ascii=False, indent=2)}
"""

    models_to_try = [
        "gemini-3.5-flash-lite",
        "gemini-3.5-flash",
    ]
    for discovered in _discover_fallback_models(client):
        if discovered not in models_to_try:
            models_to_try.append(discovered)

    last_error = None

    for model_name in models_to_try:
        for attempt in range(3):
            try:
                print(f"Trying {model_name} (attempt {attempt + 1}/3)...")
                response = client.models.generate_content(
                    model=model_name,
                    contents=prompt,
                )
                if response.text:
                    return response.text
                raise RuntimeError("Empty response text from Gemini.")
            except Exception as e:
                last_error = e
                print(f"{model_name} failed: {e}")
                if "503" in str(e) or "UNAVAILABLE" in str(e) or "429" in str(e):
                    time.sleep(5 * (attempt + 1))
                else:
                    break

    raise RuntimeError(f"All Gemini models failed. Last error: {last_error}")


def split_telegram_chunks(text, limit=3900):
    if len(text) <= limit:
        return [text]

    chunks = []
    remaining = text
    while len(remaining) > limit:
        split_at = remaining.rfind("\n", 0, limit)
        if split_at == -1:
            split_at = limit
        chunks.append(remaining[:split_at])
        remaining = remaining[split_at:].lstrip("\n")
    if remaining:
        chunks.append(remaining)
    return chunks


def send_to_telegram(text):
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        raise RuntimeError("Missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID secret.")

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    for idx, chunk in enumerate(split_telegram_chunks(text), start=1):
        payload = {
            "chat_id": chat_id,
            "text": chunk,
        }
        res = requests.post(url, json=payload, timeout=20)
        print(f"Telegram send status (part {idx}):", res.status_code, res.text)
        res.raise_for_status()


def main():
    latest_gw, players_map = get_bootstrap_data()
    last_reported = get_last_reported_gw()
    force_run = os.environ.get("FORCE_RUN", "false").strip().lower() in ("1", "true", "yes")
    target_gw_env = os.environ.get("TARGET_GW", "").strip()
    target_gw = int(target_gw_env) if target_gw_env.isdigit() else latest_gw

    print(
        f"Latest completed & checked GW: {latest_gw} | "
        f"Target GW: {target_gw} | Last reported GW: {last_reported}"
    )

    if target_gw == 0:
        print("No completed Gameweek found yet. Exiting.")
    elif target_gw <= last_reported and not force_run:
        print(f"GW {target_gw} already reported. Nothing to do.")
    else:
        data = build_summary_payload(target_gw, players_map)
        report = generate_gemini_report(target_gw, data)
        print("\n================ FINAL REPORT ================\n")
        print(report)
        print("\n==============================================\n")
        send_to_telegram(report)
        if target_gw > last_reported:
            save_last_reported_gw(target_gw)
            print(f"Saved GW {target_gw} to {STATE_FILE}.")
        else:
            print(f"Forced GW {target_gw}; keeping {STATE_FILE} at {last_reported}.")


if __name__ == "__main__":
    main()
