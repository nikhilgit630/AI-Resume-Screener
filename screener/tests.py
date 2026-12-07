"""Run with:  python manage.py test
Tests use AI_MODE=fake, so they're free and work offline."""
import io

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from docx import Document
from rest_framework.test import APIClient

from . import scoring
from .extract import ExtractionError, extract_text
from .models import ApiKey

JD = """Senior Backend Engineer. We need 3+ years of Python and Django experience,
PostgreSQL, Docker and REST APIs. Nice: Kubernetes, GCP."""

STRONG = """Asha Rao  asha@example.com
Backend developer with 5 years experience building REST APIs in Python and Django.
Daily work with PostgreSQL, Docker, Redis and GCP. Led migration to Kubernetes."""

WEAK = """Ravi Kumar  ravi@example.com
Graphic designer, 2 years experience with Photoshop, Illustrator, HTML and CSS."""


def docx_bytes(text):
    doc = Document()
    for line in text.splitlines():
        doc.add_paragraph(line)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


class ScoringTests(TestCase):
    def test_skill_overlap(self):
        score, matched, missing = scoring.skill_overlap(["python", "postgres"], [], ["Python", "PostgreSQL"])
        self.assertEqual(score, 100)
        self.assertEqual(missing, [])

    def test_missing_skills(self):
        score, _, missing = scoring.skill_overlap(["python", "go"], [], ["python"])
        self.assertEqual(score, 50)
        self.assertEqual(missing, ["go"])

    def test_cosine(self):
        self.assertAlmostEqual(scoring.cosine([1, 0], [1, 0]), 1.0)
        self.assertAlmostEqual(scoring.cosine([1, 0], [0, 1]), 0.0)


class ExtractTests(TestCase):
    def test_docx(self):
        self.assertIn("Django", extract_text("cv.docx", docx_bytes(STRONG)))

    def test_rejects_unknown_type(self):
        with self.assertRaises(ExtractionError):
            extract_text("cv.png", b"...")


@override_settings(AI_MODE="fake")
class ApiTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user("recruiter", password="pw-12345678")
        _, self.raw_key = ApiKey.create_for(user, "test")
        self.client = APIClient()
        self.client.credentials(HTTP_AUTHORIZATION=f"Api-Key {self.raw_key}")

    def test_requires_key(self):
        self.assertEqual(APIClient().get("/api/jobs/").status_code, 401)
        bad = APIClient()
        bad.credentials(HTTP_AUTHORIZATION="Api-Key nope")
        self.assertEqual(bad.get("/api/jobs/").status_code, 401)

    def test_full_flow_ranks_strong_candidate_first(self):
        r = self.client.post("/api/jobs/", {"title": "Backend", "description": JD}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        job_id = r.json()["id"]
        self.assertIn("django", r.json()["requirements"]["required_skills"])

        files = [
            SimpleUploadedFile("strong.docx", docx_bytes(STRONG)),
            SimpleUploadedFile("weak.txt", WEAK.encode()),
        ]
        r = self.client.post(f"/api/jobs/{job_id}/resumes/", {"files": files}, format="multipart")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertTrue(all(x["status"] == "done" for x in r.json()))

        r = self.client.get(f"/api/jobs/{job_id}/shortlist/")
        cands = r.json()["candidates"]
        self.assertEqual([c["filename"] for c in cands], ["strong.docx", "weak.txt"])
        self.assertGreater(cands[0]["score"], cands[1]["score"])

    def test_users_cannot_see_each_others_jobs(self):
        r = self.client.post("/api/jobs/", {"title": "Mine", "description": JD}, format="json")
        other = get_user_model().objects.create_user("other", password="pw-12345678")
        _, raw = ApiKey.create_for(other, "x")
        c2 = APIClient()
        c2.credentials(HTTP_X_API_KEY=raw)
        self.assertEqual(c2.get(f"/api/jobs/{r.json()['id']}/").status_code, 404)
