import os
import time
import requests
from dotenv import load_dotenv

load_dotenv()

TELEGRAM_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
API_URL = "http://127.0.0.1:8000/chat"

if not TELEGRAM_TOKEN:
    raise ValueError("Missing TELEGRAM_BOT_TOKEN in .env")

BASE_URL = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}"
LAST_UPDATE_ID = None


def get_updates():
    global LAST_UPDATE_ID

    url = f"{BASE_URL}/getUpdates"
    params = {"timeout": 100}

    if LAST_UPDATE_ID is not None:
        params["offset"] = LAST_UPDATE_ID + 1

    response = requests.get(url, params=params, timeout=120)
    response.raise_for_status()
    return response.json()


def send_message(chat_id, text):
    url = f"{BASE_URL}/sendMessage"
    data = {
        "chat_id": chat_id,
        "text": text
    }
    requests.post(url, data=data, timeout=60)


def format_response(result):
    data = result.get("data", [])
    explanation = result.get("explanation", "")
    parsed = result.get("parsed", {})

    msg = ""

    if explanation:
        msg += f"🧠 Insight:\n{explanation}\n\n"

    if parsed:
        intent = parsed.get("intent", "N/A")
        cluster = parsed.get("cluster", "ALL")
        month = parsed.get("month", "N/A")
        limit = parsed.get("limit", "N/A")

        msg += "📌 Query Summary:\n"
        msg += f"Intent: {intent}\n"
        msg += f"Cluster: {cluster}\n"
        msg += f"Month: {month}\n"
        msg += f"Limit: {limit}\n\n"

    if not data:
        msg += "No matching data found."
        return msg

    msg += "📊 Result:\n\n"

    for row in data[:5]:
        if "site_key" in row:
            msg += f"Site: {row.get('site_key', 'N/A')}\n"
            msg += f"Cluster: {row.get('cluster', 'N/A')}\n"
            msg += f"Month: {row.get('month', 'N/A')}\n"
            msg += f"Penalty Mins: {row.get('penalty_mins', 'N/A')}\n"
            msg += f"Penalty Amount: ₹{row.get('penalty_amount', 'N/A')}\n"
            msg += f"Operational Uptime: {row.get('operational_uptime', 'N/A')}\n"
            msg += f"SLA Status: {row.get('sla_status', 'N/A')}\n"
            msg += "-----------------\n"

        elif "cluster" in row:
            msg += f"Cluster: {row.get('cluster', 'N/A')}\n"
            msg += f"Month: {row.get('month', 'N/A')}\n"
            msg += f"Total Sites: {row.get('total_sites', row.get('site_count', 'N/A'))}\n"
            msg += f"Total Penalty Amount: ₹{row.get('total_penalty_amount', 'N/A')}\n"
            msg += f"Total Penalty Mins: {row.get('total_penalty_mins', 'N/A')}\n"
            msg += f"Avg Uptime: {row.get('avg_uptime', row.get('avg_operational_uptime', row.get('sla_percent', 'N/A')))}\n"
            msg += "-----------------\n"

        else:
            msg += f"{row}\n-----------------\n"

    return msg


def handle_message(chat_id, text):
    try:
        user_text = text.strip()

        if not user_text:
            send_message(chat_id, "Please send a valid query.")
            return

        if user_text.lower() == "/start":
            welcome_msg = (
                "🤖 Welcome to Telecom KPI Bot\n\n"
                "Ask me telecom KPI questions in plain English.\n\n"
                "Examples:\n"
                "- show worst sites in pune-2 for jan-26\n"
                "- show worst sites by penalty amount in pune-2 for jan-26\n"
                "- show worst 3 clusters by penalty amount in jan-26\n"
                "- show sla summary for jan-26\n"
                "- worst 3 clusters in jan-26\n\n"
                "Use /help to see more examples."
            )
            send_message(chat_id, welcome_msg)
            return

        if user_text.lower() == "/help":
            help_msg = (
                "📘 Sample queries:\n\n"
                "1. show worst sites in pune-2 for jan-26\n"
                "2. show best sites in pune-2 for jan-26\n"
                "3. show worst sites by penalty amount in pune-2 for jan-26\n"
                "4. show worst 3 clusters by penalty amount in jan-26\n"
                "5. show sla summary for jan-26\n"
                "6. worst 3 clusters in jan-26\n"
                "7. best 3 clusters in jan-26\n"
            )
            send_message(chat_id, help_msg)
            return

        payload = {"query": user_text}
        response = requests.post(API_URL, json=payload, timeout=180)

        if response.status_code != 200:
            send_message(chat_id, f"❌ API Error:\n{response.text}")
            return

        result = response.json()
        msg = format_response(result)
        send_message(chat_id, msg)

    except Exception as e:
        send_message(chat_id, f"Error: {str(e)}")


def main():
    global LAST_UPDATE_ID

    print("🤖 Telegram bot started...")

    while True:
        try:
            updates = get_updates()

            if "result" in updates:
                for update in updates["result"]:
                    LAST_UPDATE_ID = update["update_id"]

                    if "message" in update:
                        chat_id = update["message"]["chat"]["id"]
                        text = update["message"].get("text", "")

                        print("User:", text)
                        handle_message(chat_id, text)

            time.sleep(2)

        except Exception as e:
            print("Bot loop error:", str(e))
            time.sleep(5)


if __name__ == "__main__":
    main()