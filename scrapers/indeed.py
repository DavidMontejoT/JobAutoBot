import httpx
from bs4 import BeautifulSoup
import asyncio
from fake_useragent import UserAgent

ua = UserAgent()

COUNTRY_DOMAINS = {
    "colombia": "co.indeed.com",
    "mexico": "mx.indeed.com",
    "argentina": "ar.indeed.com",
    "españa": "es.indeed.com",
    "chile": "cl.indeed.com",
    "peru": "pe.indeed.com",
    "usa": "www.indeed.com",
}


async def scrape_indeed_jobs(keywords: str, country: str, limit: int = 20) -> list[dict]:
    """Scrapes Indeed job listings."""
    domain = COUNTRY_DOMAINS.get(country.lower(), "co.indeed.com")
    jobs = []

    keyword_encoded = keywords.replace(" ", "+")
    url = f"https://{domain}/jobs?q={keyword_encoded}&fromage=1&sort=date"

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
            cards = soup.find_all("div", class_="job_seen_beacon")[:limit]

            for card in cards:
                title_el = card.find("h2", class_="jobTitle")
                company_el = card.find("span", {"data-testid": "company-name"})
                location_el = card.find("div", {"data-testid": "text-location"})
                salary_el = card.find("div", {"data-testid": "attribute_snippet_testid"})
                link_el = card.find("a", id=lambda x: x and x.startswith("job_"))

                if not title_el:
                    continue

                href = link_el.get("href", "") if link_el else ""
                full_url = f"https://{domain}{href}" if href.startswith("/") else href

                jobs.append({
                    "title": title_el.get_text(strip=True),
                    "company": company_el.get_text(strip=True) if company_el else "N/A",
                    "location": location_el.get_text(strip=True) if location_el else country,
                    "url": full_url,
                    "source": "indeed",
                    "salary": salary_el.get_text(strip=True) if salary_el else "",
                    "description": "",
                    "posted_at": "",
                })

            await asyncio.sleep(2)
    except Exception as e:
        print(f"[Indeed Scraper] Error: {e}")

    return jobs
