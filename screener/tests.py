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


@override_settings(AI_MODE="fake")
class ShortlistTests(TestCase):
    """Buckets, counts and the dashboard pages."""

    def setUp(self):
        from . import services
        self.user = get_user_model().objects.create_user("rec", password="pw-12345678")
        self.job = services.create_job(self.user, "Backend", JD, shortlist_threshold=70)
        self.strong = services.add_resume(self.job, "strong.docx", docx_bytes(STRONG))
        self.weak = services.add_resume(self.job, "weak.txt", WEAK.encode())
        self.bad = services.add_resume(self.job, "cv.png", b"...")

    def set_score(self, resume, score):
        resume.score = score
        resume.save(update_fields=["score"])

    def test_buckets_follow_threshold(self):
        from . import stats
        self.set_score(self.strong, 85)
        self.set_score(self.weak, 55)
        self.strong.refresh_from_db()
        self.assertEqual(self.strong.bucket, "shortlisted")
        self.weak.refresh_from_db()
        self.assertEqual(self.weak.bucket, "review")       # 50 <= 55 < 70
        self.assertEqual(self.bad.bucket, "failed")

        counts = stats.resume_counts(self.job.resumes.all())
        self.assertEqual((counts["shortlisted"], counts["review"], counts["rejected"], counts["failed"]), (1, 1, 0, 1))
        self.assertEqual(counts["total"], 3)
        self.assertEqual(counts["shortlist_rate"], 50)

        self.job.shortlist_threshold = 90  # strong drops to review, weak (55 < 70) to rejected
        self.job.save()
        counts = stats.resume_counts(self.job.resumes.all())
        self.assertEqual((counts["shortlisted"], counts["review"], counts["rejected"]), (0, 1, 1))

        job = stats.jobs_with_counts().get(pk=self.job.pk)
        self.assertEqual((job.total, job.shortlisted, job.review, job.rejected, job.failed), (3, 0, 1, 1, 1))

    def test_histogram(self):
        from . import stats
        self.set_score(self.strong, 100)
        self.set_score(self.weak, 9.9)
        hist = stats.score_histogram(self.job.resumes.all())
        self.assertEqual(len(hist), 10)
        self.assertEqual(hist[0]["count"], 1)
        self.assertEqual(hist[9]["count"], 1)  # 100 lands in the 90-100 band

    def test_web_pages_render(self):
        self.client.login(username="rec", password="pw-12345678")
        for url in ["/", "/jobs/", f"/jobs/{self.job.pk}/", "/keys/"]:
            r = self.client.get(url)
            self.assertEqual(r.status_code, 200, url)
        r = self.client.get("/")
        self.assertContains(r, "Shortlist pipeline")
        self.assertContains(r, "Backend")

    def test_empty_dashboard_renders(self):
        get_user_model().objects.create_user("new", password="pw-12345678")
        self.client.login(username="new", password="pw-12345678")
        r = self.client.get("/")
        self.assertContains(r, "three steps")

    def test_create_job_and_set_threshold_from_web(self):
        self.client.login(username="rec", password="pw-12345678")
        r = self.client.post("/jobs/", {"title": "Data", "description": JD, "shortlist_threshold": 60})
        self.assertEqual(r.status_code, 302)
        from .models import Job
        job = Job.objects.get(title="Data")
        self.assertEqual(job.shortlist_threshold, 60)
        self.client.post(f"/jobs/{job.pk}/threshold/", {"shortlist_threshold": 80})
        job.refresh_from_db()
        self.assertEqual(job.shortlist_threshold, 80)
        self.client.post(f"/jobs/{job.pk}/threshold/", {"shortlist_threshold": 150})
        job.refresh_from_db()
        self.assertEqual(job.shortlist_threshold, 80)  # invalid value ignored

    def test_csv_export(self):
        self.set_score(self.strong, 85)
        self.set_score(self.weak, 20)
        self.client.login(username="rec", password="pw-12345678")
        rows = self.client.get(f"/jobs/{self.job.pk}/export.csv").content.decode().splitlines()
        self.assertEqual(len(rows), 3)  # header + 2 scored (the failed one is left out)
        rows = self.client.get(f"/jobs/{self.job.pk}/export.csv?bucket=shortlisted").content.decode().splitlines()
        self.assertEqual(len(rows), 2)
        self.assertIn("strong.docx", rows[1])

    def test_other_users_cannot_open_job(self):
        get_user_model().objects.create_user("other", password="pw-12345678")
        self.client.login(username="other", password="pw-12345678")
        self.assertEqual(self.client.get(f"/jobs/{self.job.pk}/").status_code, 404)
        self.assertEqual(self.client.get(f"/jobs/{self.job.pk}/export.csv").status_code, 404)

    def test_api_stats_threshold_and_bucket_filter(self):
        self.set_score(self.strong, 85)
        self.set_score(self.weak, 20)
        _, raw = ApiKey.create_for(self.user, "t")
        c = APIClient()
        c.credentials(HTTP_AUTHORIZATION=f"Api-Key {raw}")

        r = c.get("/api/stats/")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["resumes"]["shortlisted"], 1)
        self.assertEqual(r.json()["resumes"]["failed"], 1)

        r = c.get(f"/api/jobs/{self.job.pk}/")
        self.assertEqual(r.json()["counts"]["shortlisted"], 1)

        r = c.get(f"/api/jobs/{self.job.pk}/shortlist/?bucket=shortlisted")
        self.assertEqual([x["filename"] for x in r.json()["candidates"]], ["strong.docx"])
        self.assertEqual(r.json()["candidates"][0]["bucket"], "shortlisted")

        r = c.patch(f"/api/jobs/{self.job.pk}/", {"shortlist_threshold": 90}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["counts"]["shortlisted"], 0)
        self.assertEqual(c.patch(f"/api/jobs/{self.job.pk}/", {"shortlist_threshold": 101}, format="json").status_code, 400)
        self.assertEqual(c.patch(f"/api/jobs/{self.job.pk}/", {"title": "x"}, format="json").status_code, 400)

    def test_bad_shortlist_params_give_400(self):
        _, raw = ApiKey.create_for(self.user, "t")
        c = APIClient()
        c.credentials(HTTP_AUTHORIZATION=f"Api-Key {raw}")
        self.assertEqual(c.get(f"/api/jobs/{self.job.pk}/shortlist/?top=abc").status_code, 400)
        self.assertEqual(c.get(f"/api/jobs/{self.job.pk}/shortlist/?bucket=nope").status_code, 400)
