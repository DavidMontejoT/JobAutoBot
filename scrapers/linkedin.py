import httpx
from bs4 import BeautifulSoup
import asyncio
from fake_useragent import UserAgent

ua = UserAgent()

COUNTRY_CODES = {
    "colombia": "co",
    "mexico": "mx",
    "argentina": "ar",
    "españa": "es",
    "chile": "cl",
    "peru": "pe",
    "usa": "us",
}

async def scrape_linkedin_jobs(keywords: str, country: str, limit: int = 20) -> list[dict]:
    """Scrapes LinkedIn public job listings (no login required)."""
    country_code = COUNTRY_CODES.get(country.lower(), "co")
    jobs = []

    keyword_encoded = keywords.replace(" ", "%20")
    url = (
        f"https://www.linkedin.com/jobs/search?"
        f"keywords={keyword_encoded}&location={country_code.upper()}"
        f"&f_TPR=r86400&start=0"  # last 24 hours
    )

    headers = {
        "User-Agent": ua.random,
        "Accept-Language": "es-ES,es;q=0.9",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    }

    try:
        async with httpx.AsyncClient(timeout=30, follow_redirects=True) as client:
            resp = await client.get(url, headers=headers)
            if resp.status_code != 200:
                return []

            soup = BeautifulSoup(resp.text, "html.parser")
            cards = soup.find_all("div", class_="base-card")[:limit]

            for card in cards:
                title_el = card.find("h3", class_="base-search-card__title")
                company_el = card.find("h4", class_="base-search-card__subtitle")
                location_el = card.find("span", class_="job-search-card__location")
                link_el = card.find("a", class_="base-card__full-link")
                time_el = card.find("time")

                if not title_el or not link_el:
                    continue

                jobs.append({
                    "title": title_el.get_text(strip=True),
                    "company": company_el.get_text(strip=True) if company_el else "N/A",
                    "location": location_el.get_text(strip=True) if location_el else country,
                    "url": link_el.get("href", "").split("?")[0],
                    "source": "linkedin",
                    "salary": "",
                    "description": "",
                    "posted_at": time_el.get("datetime", "") if time_el else "",
                })

            await asyncio.sleep(2)  # rate limiting
    except Exception as e:
        print(f"[LinkedIn Scraper] Error: {e}")

    return jobs
