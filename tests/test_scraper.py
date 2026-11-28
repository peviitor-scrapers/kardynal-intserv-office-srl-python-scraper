import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import scraper  # noqa: E402


JOB_URL = scraper.KNOWN_AD_URLS[0]
OTHER_URL = "https://www.publi24.ro/anunturi/locuri-de-munca/anunt/alt-angajator/abc123.html"

PROFILE = f"""<!doctype html><html><body>
<a href="{JOB_URL}">Electrician in constructii</a>
<a href="{OTHER_URL}">Alt anunt</a>
<a href="{JOB_URL}#tab-member-items">duplicat</a>
<a href="https://www.publi24.ro/public-user-profile-8ggdd481f1if7i9gd73hfefh92g74670">profil</a>
</body></html>"""


def ad_page(employer="SC KARDYNAL INTSERV OFFICE SRL", posted=None, valid_through=None,
            title="Electrician in constructii", locality="BARCANESTI", region="Prahova"):
    posted = posted or date.today().isoformat()
    extra = ""
    if valid_through:
        extra = f', "validThrough": "{valid_through}"'
    # Publi24 pune newlineuri reale în description, deci JSON-ul e invalid strict.
    return f"""<!doctype html><html><body>
<script type="application/ld+json">
{{
  "@context": "https://schema.org",
  "@type": "JobPosting",
  "title": "{title}",
  "description": "Cerinte:\n- studii de specialitate\n- experienta minim 2 ani",
  "datePosted": "{posted}"{extra},
  "hiringOrganization": {{"@type": "Organization", "name": "{employer}"}},
  "jobLocation": {{"@type": "Place", "address": {{"@type": "PostalAddress",
      "addressLocality": "{locality}", "addressRegion": "{region}",
      "addressCountry": "RO"}}}},
  "employmentType": "full time"
}}
</script>
</body></html>"""


class TestProfileLinks(unittest.TestCase):
    def test_only_unique_ad_urls(self):
        self.assertEqual(scraper.ad_urls_from_profile(PROFILE), [JOB_URL, OTHER_URL])

    def test_no_ads(self):
        self.assertEqual(scraper.ad_urls_from_profile("<html><body>x</body></html>"), [])


class TestNormalizeCompany(unittest.TestCase):
    def test_variants(self):
        expected = scraper.normalize_company(scraper.COMPANY)
        for raw in ("SC KARDYNAL INTSERV OFFICE SRL",
                    "KARDYNAL INTSERV OFFICE S.R.L.",
                    "Kardynal Intserv Office SRL"):
            with self.subTest(raw=raw):
                self.assertEqual(scraper.normalize_company(raw), expected)

    def test_other_company(self):
        self.assertNotEqual(scraper.normalize_company("ALTA FIRMA SRL"),
                            scraper.normalize_company(scraper.COMPANY))


class TestExtractJobPosting(unittest.TestCase):
    def test_raw_newlines_in_description(self):
        posting = scraper.extract_jobposting(ad_page())
        self.assertEqual(posting["@type"], "JobPosting")
        self.assertEqual(posting["title"], "Electrician in constructii")

    def test_graph_container(self):
        page = """<script type="application/ld+json">
        {"@graph":[{"@type":"WebSite"},{"@type":"JobPosting","title":"X"}]}
        </script>"""
        self.assertEqual(scraper.extract_jobposting(page)["title"], "X")

    def test_no_jsonld(self):
        self.assertEqual(scraper.extract_jobposting("<html>x</html>"), {})


class TestParseJob(unittest.TestCase):
    def test_fields(self):
        job = scraper.parse_job(scraper.extract_jobposting(ad_page()), JOB_URL)
        self.assertEqual(job["title"], "Electrician in constructii")
        self.assertEqual(job["url"], JOB_URL)
        self.assertEqual(job["locality"], "Barcanesti")
        self.assertEqual(job["employer"], "SC KARDYNAL INTSERV OFFICE SRL")
        self.assertEqual(job["posted"], date.today().isoformat())

    def test_ploiesti(self):
        job = scraper.parse_job(scraper.extract_jobposting(
            ad_page(title="Proiectant tablouri electrice (e-plan)", locality="Ploiesti")), JOB_URL)
        self.assertEqual(job["locality"], "Ploiesti")

    def test_missing_fields(self):
        page = """<script type="application/ld+json">
        {"@type":"JobPosting","title":"X","datePosted":null,
         "hiringOrganization":"KARDYNAL INTSERV OFFICE SRL","jobLocation":[]}
        </script>"""
        job = scraper.parse_job(scraper.extract_jobposting(page), "u")
        self.assertEqual(job["employer"], "KARDYNAL INTSERV OFFICE SRL")
        self.assertEqual(job["locality"], "")
        self.assertEqual(job["posted"], "")


class TestValidation(unittest.TestCase):
    def test_target_only_this_employer(self):
        self.assertTrue(scraper.is_target(scraper.extract_jobposting(ad_page())))
        self.assertFalse(scraper.is_target(scraper.extract_jobposting(
            ad_page(employer="ALTA FIRMA SRL"))))

    def test_fresh_180_days(self):
        today = date(2026, 11, 28)
        self.assertTrue(scraper.is_fresh({"posted": "2026-06-01"}, today))
        self.assertFalse(scraper.is_fresh(
            {"posted": (today - timedelta(days=181)).isoformat()}, today))
        self.assertFalse(scraper.is_fresh({"posted": ""}, today))
        self.assertFalse(scraper.is_fresh({"posted": "nu e data"}, today))
        self.assertFalse(scraper.is_fresh(
            {"posted": (today + timedelta(days=1)).isoformat()}, today))

    def test_expired(self):
        self.assertFalse(scraper.is_fresh(
            {"posted": date.today().isoformat(),
             "valid_through": (date.today() - timedelta(days=1)).isoformat()}))


class TestBuildJob(unittest.TestCase):
    def test_fields(self):
        job = scraper.build_job(scraper.parse_job(
            scraper.extract_jobposting(ad_page()), JOB_URL))
        self.assertEqual(job["company"], scraper.COMPANY)
        self.assertEqual(job["cif"], "31508441")
        self.assertEqual(job["location"], ["Barcanesti"])
        self.assertEqual(job["status"], "scraped")
        self.assertRegex(job["date"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")

    def test_no_personal_data(self):
        job = scraper.build_job(scraper.parse_job(
            scraper.extract_jobposting(ad_page()), JOB_URL))
        for key in ("email", "phone", "telefon", "cv", "person", "contact"):
            self.assertNotIn(key, job)


class TestMain(unittest.TestCase):
    def fake_fetch(self, url):
        if url == scraper.PROFILE_URL:
            return PROFILE
        if url in scraper.KNOWN_AD_URLS:
            index = scraper.KNOWN_AD_URLS.index(url)
            return ad_page(title=f"Job Kardynal {index + 1}")
        return ad_page(employer="ALTA FIRMA SRL")

    def run_main(self, argv):
        out = io.StringIO()
        with patch.object(scraper, "fetch_text", side_effect=self.fake_fetch), \
             patch.object(scraper, "upload", return_value='{"count":1}') as upload_mock, \
             patch.object(sys, "argv", ["scraper.py"] + argv), \
             redirect_stdout(out):
            scraper.main()
        return out.getvalue(), upload_mock

    def test_dry_run_does_not_upload(self):
        output, upload_mock = self.run_main([])
        self.assertIn("DRY RUN", output)
        upload_mock.assert_not_called()
        payload = json.loads(output.split("JSON pentru peviitor:\n", 1)[1].split("\nDRY RUN", 1)[0])
        self.assertEqual(len(payload), 2)
        self.assertEqual(payload[0]["location"], ["Barcanesti"])

    def test_upload_sends_only_target_jobs(self):
        output, upload_mock = self.run_main(["--upload"])
        self.assertIn("Uploading...", output)
        upload_mock.assert_called_once()
        self.assertEqual(len(upload_mock.call_args[0][0]), 2)


if __name__ == "__main__":
    unittest.main()
