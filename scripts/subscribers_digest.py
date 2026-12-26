"""Weekly D1 subscriber digest. Secrets come from the environment, never arguments."""

import json
import os
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx


def main():
    proxy = os.environ["TELEGRAM_PROXY_URL"]
    if not proxy.startswith("http://"):
        raise ValueError("An explicit HTTP VPN proxy is required")
    state_path = Path(os.environ["SATURLY_DIGEST_STATE"])
    state = json.loads(state_path.read_text()) if state_path.exists() else {}
    sent = set(state.get("sent", []))
    account = os.environ["CLOUDFLARE_ACCOUNT_ID"]
    database = os.environ["SATURLY_D1_DATABASE_ID"]
    with httpx.Client(proxy=proxy, timeout=30, trust_env=False) as client:
        response = client.post(
            f"https://api.cloudflare.com/client/v4/accounts/{account}/d1/database/{database}/query",
            headers={"Authorization": "Bearer " + os.environ["CLOUDFLARE_API_TOKEN"]},
            json={"sql": "SELECT email, created_at, country FROM subscribers ORDER BY created_at, email"},
        )
        if response.status_code != 200:
            raise RuntimeError(f"D1 request failed: HTTP {response.status_code}")
        data = response.json()
        if not data.get("success"):
            raise RuntimeError("D1 query failed")
        rows = data["result"][0]["results"]
    fresh = [row for row in rows if row["email"] not in sent]
    if not fresh:
        return
    lines = ["📬 saturly — новые подписчики", ""]
    for row in fresh:
        date = datetime.fromisoformat(row["created_at"]).replace(tzinfo=ZoneInfo("UTC"))
        date = date.astimezone(ZoneInfo("Europe/Moscow")).strftime("%d.%m.%Y %H:%M")
        lines.append(f"• {row['email']} · {date} МСК · {row['country'] or 'страна неизвестна'}")
    lines.extend(["", f"Новых: {len(fresh)}", f"Всего подписчиков: {len(rows)}"])
    # Split at line boundaries to stay below Telegram's message limit.
    chunks = [""]
    for line in lines:
        if len(chunks[-1]) + len(line) + 1 > 3800:
            chunks.append("")
        chunks[-1] += line + "\n"
    with httpx.Client(proxy=proxy, timeout=30, trust_env=False) as client:
        for chunk in chunks:
            response = client.post(
                "https://api.telegram.org/bot" + os.environ["TELEGRAM_BOT_TOKEN"] + "/sendMessage",
                json={"chat_id": os.environ["TELEGRAM_ADMIN_CHAT_ID"], "text": chunk},
            )
            if response.status_code != 200 or not response.json().get("ok"):
                raise RuntimeError("Telegram delivery failed; state was not advanced")
    state_path.parent.mkdir(parents=True, exist_ok=True)
    temporary = state_path.with_suffix(".tmp")
    temporary.write_text(json.dumps({"sent": sorted(sent | {r['email'] for r in fresh})}))
    temporary.chmod(0o600)
    temporary.replace(state_path)


if __name__ == "__main__":
    main()
