#!/usr/bin/env python3
"""Scraper pentru KARDYNAL INTSERV OFFICE SRL (CIF 31508441).

Sursa: anunțurile publice de pe Publi24 ale acestei firme
(https://www.publi24.ro/public-user-profile-8ggdd481f1if7i9gd73hfefh92g74670).

Verificări făcute înainte de scraper:
  - peviitor: `/v1/search/?company=KARDYNAL INTSERV OFFICE SRL` -> 404 (0 joburi);
  - ANOFM (`employer_tax_code=31508441`) -> 0 anunțuri;
  - sitele firmei (kindustrial.ro) nu are pagină de cariere (verificat în HTML);
  - anunțul de pe ime.upg-ploiesti.ro/anunturi/angajare-ts-3 e din 16.06.2022,
    deci e prea vechi ca să fie încărcat (regulă: <= 180 zile).

Reguli respectate:
  - numai GET către pagini publice, fără formulare sau API-uri private;
  - GDPR: citim doar câmpurile JSON-LD `JobPosting`; nu citim telefonul mascat,
    mesajele sau utilizatorul care a publicat anunțul;
  - încărcăm numai joburile cu `datePosted` de cel mult 180 de zile și neexpirate.

Rulare:
    python scraper.py            # dry run, nimic nu se trimite
    python scraper.py --upload   # trimite joburile către peviitor
"""

import html
import json
import re
import sys
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone

CIF = "31508441"
COMPANY = "KARDYNAL INTSERV OFFICE SRL"
PROFILE_URL = "https://www.publi24.ro/public-user-profile-8ggdd481f1if7i9gd73hfefh92g74670"
UPLOAD_URL = "https://api.peviitor.ro/v1/scraper/jobs/upload/"
USER_AGENT = "kardynal-intserv-office-python-scraper"
FRESH_DAYS = 180

# URL-uri cunoscute, ca rezervă dacă profilul public își schimbă structura.
KNOWN_AD_URLS = [
    "https://www.publi24.ro/anunturi/locuri-de-munca/constructii-arhitectura-design/electricieni/anunt/electrician-in-constructii/7d47f152f7hg7e73d8df03g348gfef46.html",
    "https://www.publi24.ro/anunturi/locuri-de-munca/constructii-arhitectura-design/electricieni/anunt/proiectant-tablouri-electrice-e-plan/f92d46g006d37755eie7g1h5800g0f55.html",
]

HREF_RE = re.compile(r'href=["\']([^"\']+)["\']')
JSONLD_RE = re.compile(
    r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
    re.S | re.I,
)
# peviitor păstrează numele localităților fără diacritice (ex. "Ploiesti").
LOCALITY = {
    "BARCANESTI": "Barcanesti",
    "PLOIESTI": "Ploiesti",
}
DIACRITICS = str.maketrans({
    "Ă": "A", "ă": "A", "Â": "A", "â": "A", "Î": "I", "î": "I",
    "Ș": "S", "ș": "S", "Ş": "S", "ş": "S", "Ț": "T", "ț": "T",
    "Ţ": "T", "ţ": "T",
})


def fetch_text(url):
    """Download a public page with a plain GET and return its text."""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read().decode("utf-8", "replace")


def clean_text(value):
    """Collapse whitespace in a string."""
    return " ".join(value.split()) if isinstance(value, str) else ""


def normalize_company(value):
    """'SC KARDYNAL INTSERV OFFICE SRL' -> nume comparabil."""
    text = clean_text(value).upper().translate(DIACRITICS)
    text = re.sub(r"[^A-Z0-9]+", " ", text).strip()
    text = re.sub(r"^(SC|S C)\s+", "", text)
    text = re.sub(r"\s+(SRL|S R L|SR L)$", "", text)
    return re.sub(r"\s+", "", text)


def ad_urls_from_profile(page_html, base=PROFILE_URL):
    """Return the unique ad URLs linked from the public user profile."""
    urls = []
    for href in HREF_RE.findall(page_html):
        href = html.unescape(href)
        if "/anunt/" not in href:
            continue
        url = urllib.parse.urljoin(base, href).split("#", 1)[0]
        if url not in urls:
            urls.append(url)
    return urls


def extract_jobposting(page_html):
    """Parse the JobPosting JSON-LD block; Publi24 allows raw newlines in strings."""
    for raw in JSONLD_RE.findall(page_html):
        try:
            data = json.loads(html.unescape(raw.strip()), strict=False)
        except (ValueError, TypeError):
            continue
        items = data if isinstance(data, list) else [data]
        for item in items:
            if isinstance(item, dict) and item.get("@type") == "JobPosting":
                return item
        for item in items:
            if not isinstance(item, dict):
                continue
            graph = item.get("@graph")
            if isinstance(graph, list):
                for node in graph:
                    if isinstance(node, dict) and node.get("@type") == "JobPosting":
                        return node
    return {}


def named_value(value):
    """Accept both JSON-LD strings and objects with a `name` field."""
    if isinstance(value, dict):
        value = value.get("name", "")
    return clean_text(value)


def normalize_locality(address):
    """'BARCANESTI' + 'Prahova' -> 'Barcanesti' (forma folosită în peviitor)."""
    if not isinstance(address, dict):
        return ""
    locality = clean_text(address.get("addressLocality"))
    return LOCALITY.get(locality.upper().translate(DIACRITICS), locality.title())


def parse_job(posting, url):
    """Extract the peviitor-relevant fields from a JobPosting object."""
    location = posting.get("jobLocation") or {}
    if isinstance(location, list):
        location = location[0] if location else {}
    address = location.get("address") if isinstance(location, dict) else {}
    return {
        "url": url,
        "title": clean_text(posting.get("title")),
        "posted": clean_text(posting.get("datePosted"))[:10],
        "valid_through": clean_text(posting.get("validThrough"))[:10],
        "employer": named_value(posting.get("hiringOrganization")),
        "locality": normalize_locality(address),
    }


def is_target(posting):
    """Keep only ads whose JSON-LD employer is this legal entity."""
    return normalize_company(named_value(posting.get("hiringOrganization"))) == normalize_company(COMPANY)


def is_fresh(job, today=None):
    """Only jobs posted in the last 180 days and not expired may be uploaded."""
    today = today or date.today()
    try:
        posted = date.fromisoformat(job.get("posted", ""))
    except ValueError:
        return False
    if not timedelta(days=0) <= today - posted <= timedelta(days=FRESH_DAYS):
        return False
    if job.get("valid_through"):
        try:
            if date.fromisoformat(job["valid_through"]) < today:
                return False
        except ValueError:
            return False
    return True


def build_job(job):
    """Convert one Publi24 ad into the peviitor JSON format (no personal data)."""
    return {
        "url": job["url"],
        "title": job["title"],
        "company": COMPANY,
        "cif": CIF,
        "location": [job["locality"]],
        "date": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "status": "scraped",
    }


def upload(jobs):
    """Send the jobs to peviitor and return the API's answer."""
    body = json.dumps(jobs, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        UPLOAD_URL,
        data=body,
        method="POST",
        headers={"Content-Type": "application/json", "User-Agent": USER_AGENT},
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read().decode("utf-8")


def main():
    urls = ad_urls_from_profile(fetch_text(PROFILE_URL))
    for url in KNOWN_AD_URLS:
        if url not in urls:
            urls.append(url)

    target = []
    broken = 0
    other_employers = 0
    for url in urls:
        try:
            page = fetch_text(url)
        except Exception as exc:  # pragma: no cover - retea
            print("EROARE la citirea anunțului:", url, exc)
            broken += 1
            continue
        posting = extract_jobposting(page)
        if not posting:
            broken += 1
            continue
        if not is_target(posting):
            other_employers += 1
            continue
        job = parse_job(posting, url)
        if not job["title"]:
            broken += 1
            continue
        target.append(job)

    today = date.today()
    fresh = [job for job in target if is_fresh(job, today)]
    stale = [job for job in target if not is_fresh(job, today)]
    peviitor_jobs = [build_job(job) for job in fresh]

    print(f"Sursa: Publi24 ({PROFILE_URL})")
    print(f"URL-uri anunțuri în profil: {len(urls)}")
    print(f"Anunțuri ale entității {COMPANY} (CIF {CIF}): {len(target)}")
    print(f"Alți angajatori: {other_employers} | Pagini fără JobPosting: {broken}")
    print(f"Proaspete (<= {FRESH_DAYS} zile): {len(fresh)} | Mai vechi: {len(stale)}")

    if stale:
        print("\nAnunțuri ale firmei, dar mai vechi de 180 de zile (nu se încarcă):")
        for job in stale:
            print(f"  - {job['title']} | {job['locality']} | publicat {job['posted']}")

    print("\nJSON pentru peviitor:")
    print(json.dumps(peviitor_jobs, indent=2, ensure_ascii=False))

    if "--upload" in sys.argv:
        if peviitor_jobs:
            print("Uploading...")
            print(upload(peviitor_jobs))
        else:
            print("No valid jobs - nothing to upload.")
    else:
        print("DRY RUN - nothing was sent. Run with --upload to send the jobs.")


if __name__ == "__main__":
    main()
