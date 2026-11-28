# kardynal-intserv-office-srl-python-scraper

Scraper Python pentru joburile **KARDYNAL INTSERV OFFICE SRL** (CIF `31508441`), pentru [peviitor.ro](https://peviitor.ro).

## Sursă

[Sursa este profilul public Publi24 al firmei](https://www.publi24.ro/public-user-profile-8ggdd481f1if7i9gd73hfefh92g74670). Fiecare anunț conține un bloc JSON-LD `JobPosting` cu `hiringOrganization` = exact această entitate (`SC KARDYNAL INTSERV OFFICE SRL`).

Verificări făcute înainte de scraper:

- `GET https://api.peviitor.ro/v1/firme/company/?cif=31508441` → firmă activă, fără `scraperFile`;
- `GET https://api.peviitor.ro/v1/search/?company=KARDYNAL%20INTSERV%20OFFICE%20SRL` → 404, deci **0 joburi** deja în peviitor (nu se dublează nimic); `?q=KARDYNAL` → 404;
- ANOFM (`employer_tax_code=31508441`) → 0 anunțuri;
- `kindustrial.ro` → HTML verificat: site fără pagină de cariere (`/cariere/`, `/joburi/`, `/cv/` → 404), sitemap-urile nu conțin joburi;
- singurul scraper Publi24 existent e cel al firmei ISS (profil și CIF diferite);
- [anunțul UPG Ploiești](https://ime.upg-ploiesti.ro/anunturi/angajare-ts-3) indicat de mentor e publicat pe **16.06.2022** — are 3 poziții, dar e mult mai vechi de 180 de zile, deci **nu poate fi încărcat** conform regulii. Pagini învecinate din aceeași secțiune sunt tot din 2022.

## Ce citește

- numai paginile HTML publice ale anunțurilor, prin `GET` simplu;
- numai câmpurile JSON-LD `JobPosting`: `title`, `datePosted`, `validThrough`, `hiringOrganization`, `jobLocation`;
- **nu** citește telefonul (mascat de Publi24), mesajele, CV-urile sau utilizatorul care a publicat anunțul (GDPR — niciun dat personal nu e colectat sau salvat).

Filtrări:

- anunțul e păstrat doar dacă angajatorul normalizat din JSON-LD coincide cu `KARDYNAL INTSERV OFFICE SRL` (prefixul `SC` și forma `S.R.L.` sunt acceptate);
- se păstrează numai joburile cu `datePosted` în ultimele **180 de zile** și neexpirate (`validThrough`);
- localitatea e adusă la forma folosită în peviitor (`BARCANESTI` → `Barcanesti`, `Ploiesti` → `Ploiesti`);
- anunțurile șterse de pe Publi24 (HTTP 410) sunt ignorate automat.

## Rulare

```bash
python scraper.py            # dry-run implicit, nu trimite nimic
python scraper.py --upload   # trimite joburile către API-ul peviitor
python -m unittest discover -s tests -v
```

Implicit e **dry-run**: scraperul afișează JSON-ul ce ar fi trimis, dar nu face `POST`. Uploadul se face doar cu `--upload`.

## Detalii tehnice

- Python 3, doar biblioteca standard (`urllib`, `re`, `json`, `datetime`);
- Publi24 are newline-uri reale în câmpul `description` din JSON-LD, deci parsarea folosește `json.loads(..., strict=False)`;
- URL-urile anunțurilor sunt extrase din profil, cu o listă `KNOWN_AD_URLS` ca rezervă dacă profilul își schimbă structura;
- `--upload` trimite către `https://api.peviitor.ro/v1/scraper/jobs/upload/`.
