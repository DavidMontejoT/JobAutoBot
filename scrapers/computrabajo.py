import httpx
from bs4 import BeautifulSoup
import asyncio
from fake_useragent import UserAgent

ua = UserAgent()

COUNTRY_DOMAINS = {
    "colombia": "co.computrabajo.com",
    "mexico": "www.computrabajo.com.mx",
    "argentina": "ar.computrabajo.com",
    "españa": "www.computrabajo.com",
    "chile": "cl.computrabajo.com",
    "peru": "pe.computrabajo.com",
}


async def scrape_computrabajo_jobs(keywords: str, country: str, limit: int = 20) -> list[dict]:
    """Scrapes Computrabajo job listings."""
    domain = COUNTRY_DOMAINS.get(country.lower(), "co.computrabajo.com")
    jobs = []

    keyword_encoded = keywords.replace(" ", "-").lower()
    url = f"https://{domain}/trabajo-de-{keyword_encoded}"

    headers = {
        "User-Agent": ua.random,
        "Accept-Language": "es-ES,es;q=0.9",
    }

    try:
        async with httpx.AsyncClient(timeout=30, follow_redirects=True) as client:
            resp = await client.get(url, headers=headers)
            if resp.status_code != 200:
                return []

            soup = BeautifulSoup(resp.text, "html.parser")
            cards = soup.find_all("article", class_="box_offer")[:limit]

            for card in cards:
                title_el = card.find("h2")
                company_el = card.find("a", class_="fc_base t_ellipsis")
                location_el = card.find("p", class_="fs16 fc_base mt5")
                link_el = title_el.find("a") if title_el else None

                if not title_el or not link_el:
                    continue

                href = link_el.get("href", "")
                full_url = f"https://{domain}{href}" if href.startswith("/") else href

                jobs.append({
                    "title": title_el.get_text(strip=True),
                    "company": company_el.get_text(strip=True) if company_el else "N/A",
                    "location": location_el.get_text(strip=True) if location_el else country,
                    "url": full_url,
                    "source": "computrabajo",
                    "salary": "",
                    "description": "",
                    "posted_at": "",
                })

            await asyncio.sleep(2)
    except Exception as e:
        print(f"[Computrabajo Scraper] Error: {e}")

    return jobs
