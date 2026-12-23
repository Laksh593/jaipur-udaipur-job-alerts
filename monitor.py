import hashlib
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.parse import urljoin, urlparse, urlunparse, parse_qsl, urlencode

import requests
from bs4 import BeautifulSoup

BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()

STATE_FILE = Path("seen_jobs.json")
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
    )
}

# Matches all 32 target roles & common variations while skipping senior/lead roles
INCLUDE_RE = re.compile(
    r"\b("
    r"(software|full[\s-]?stack|back[\s-]?end|front[\s-]?end|web|application|app|mobile|android|ios|flutter|react[\s-]?native|"
    r"python|java|j2ee|spring[\s-]?boot|\.net|dotnet|c#|asp\.net|node\.?js|javascript|typescript|react|angular|vue|"
    r"php|laravel|mern|mean|django|flask|fastapi|ruby|golang|go|rust|c\+\+|"
    r"ai/?ml|ai|ml|machine\s+learning|deep\s+learning|generative\s+ai|gen\s*ai|applied\s+ai|llm|nlp|computer\s+vision|data|data\s+science|"
    r"cloud|devops|qa|automation|test|salesforce|sap|sql|database|cyber\s*security)"
    r"[\s\-/]*(development|engineering)?[\s\-/]*"
    r"(engineer|developer|programmer|scientist|trainee|intern|sde|associate|analyst)"
    r"|data\s+scientist(\s+i|\s+1|\s+trainee|\s+intern)?"
    r"|applied\s+scientist|research\s+scientist"
    r"|graduate\s+(engineer|software|data)\s+trainee"
    r"|software\s+engineer\s+(i|1|trainee)\b"
    r"|sde[\s-]?1\b"
    r"|associate\s+(software|system|technology|data|engineer|developer|scientist)\b"
    r"|junior\s+(software|developer|engineer|programmer|data\s+scientist)\b"
    r"|fresher\s+(developer|engineer|it|software|data\s+scientist)\b"
    r")\b",
    re.I,
)
# Filters out senior/experienced roles and unrelated departments
EXCLUDE_RE = re.compile(
    r"\b(senior|sr\.?|lead|principal|staff|architect|manager|head|director|vp|chief|"
    r"ii|iii|iv|3\+|4\+|5\+|6\+|7\+|8\+|10\+|"
    r"business\s+development|bde|sales|marketing|seo|hr|human\s+resource|recruiter|"
    r"content\s+writer|copywriter|graphic\s+designer|ui/?ux|video\s+editor|accountant|telecaller)\b",
    re.I,
)


def clean_url(url: str) -> str:
    parsed = urlparse(url)
    query = [(k, v) for k, v in parse_qsl(parsed.query) if k.lower() not in {"srsltid", "utm_source", "utm_medium", "utm_campaign"}]
    return urlunparse(parsed._replace(query=urlencode(query)))


def send_telegram(text: str) -> None:
    if not BOT_TOKEN or not CHAT_ID:
        print("[Telegram skipped]", text)
        return
    api = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    try:
        requests.post(
            api,
            json={"chat_id": CHAT_ID, "text": text, "disable_web_page_preview": True},
            timeout=15,
        )
    except Exception as e:
        print(f"Telegram send error: {e}")


def check_company(company: dict) -> tuple[str, list[dict]]:
    name, city, url = company["name"], company["city"], company["url"]
    found = []
    try:
        resp = requests.get(url, headers=HEADERS, timeout=20)
        resp.raise_for_status()
    except Exception as e:
        print(f"[SKIP] {name}: {e}")
        return name, found

    soup = BeautifulSoup(resp.text, "html.parser")
    seen_local = set()

    for tag in soup.find_all(["a", "h2", "h3", "h4", "li"]):
        title = " ".join(tag.get_text(" ", strip=True).split())
        if not title or len(title) < 8 or len(title) > 120:
            continue
        if INCLUDE_RE.search(title) and not EXCLUDE_RE.search(title):
            href = url
            if tag.name == "a" and tag.get("href"):
                href = clean_url(urljoin(url, tag["href"]))
            job_id = hashlib.sha256(f"{name}|{title.lower()}|{href}".encode()).hexdigest()[:16]
            if job_id not in seen_local:
                seen_local.add(job_id)
                found.append({"id": job_id, "city": city, "company": name, "title": title, "url": href})
    return name, found


def main() -> None:
    companies = json.loads(Path("companies.json").read_text(encoding="utf-8"))
    is_first_run = not STATE_FILE.exists()
    seen_ids = set(json.loads(STATE_FILE.read_text(encoding="utf-8"))) if not is_first_run else set()

    new_hits = []
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = [pool.submit(check_company, c) for c in companies]
        for f in as_completed(futures):
            _, jobs = f.result()
            for job in jobs:
                if job["id"] not in seen_ids:
                    seen_ids.add(job["id"])
                    new_hits.append(job)

    STATE_FILE.write_text(json.dumps(sorted(seen_ids), indent=2), encoding="utf-8")

    if is_first_run:
        send_telegram(f"Job monitor initialized! Tracking {len(companies)} Jaipur & Udaipur companies ({len(seen_ids)} existing listings saved as baseline).")
        return

    for job in new_hits:
        msg = (
            f"NEW JOB [{job['city']}]\n"
            f"Company: {job['company']}\n"
            f"Role: {job['title']}\n"
            f"Apply: {job['url']}"
        )
        send_telegram(msg)

    print(f"Done. New matches sent: {len(new_hits)}")


if __name__ == "__main__":
    main()
