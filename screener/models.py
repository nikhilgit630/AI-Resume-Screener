import hashlib
import secrets

from django.conf import settings
from django.core.validators import MaxValueValidator
from django.db import models

# Candidates scoring within this many points below a job's shortlist threshold
# land in "review" (worth a human look); anything lower is "rejected".
REVIEW_BAND = 20
DEFAULT_SHORTLIST_THRESHOLD = 70


class ApiKey(models.Model):
    """A key that lets a program call the public API on behalf of a user.

    We never store the raw key, only its SHA-256 hash (same idea as passwords).
    The raw key is shown once, when it's created.
    """

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="api_keys")
    name = models.CharField(max_length=100)
    prefix = models.CharField(max_length=12, db_index=True)  # first chars, to find the key quickly
    key_hash = models.CharField(max_length=64, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_used_at = models.DateTimeField(null=True, blank=True)
    revoked = models.BooleanField(default=False)

    def __str__(self):
        return f"{self.name} ({self.prefix}…)"

    @staticmethod
    def hash(raw: str) -> str:
        return hashlib.sha256(raw.encode()).hexdigest()

    @classmethod
    def create_for(cls, user, name: str) -> tuple["ApiKey", str]:
        raw = "rs_" + secrets.token_urlsafe(32)
        key = cls.objects.create(user=user, name=name, prefix=raw[:12], key_hash=cls.hash(raw))
        return key, raw


class Job(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="jobs")
    title = models.CharField(max_length=200)
    description = models.TextField()
    # Filled by the AI: {"required_skills": [...], "nice_to_have_skills": [...], "min_years_experience": n, ...}
    requirements = models.JSONField(default=dict, blank=True)
    embedding = models.JSONField(default=list, blank=True)
    # Score (0-100) a candidate needs to be shortlisted. Recruiters tune it per job.
    shortlist_threshold = models.PositiveSmallIntegerField(
        default=DEFAULT_SHORTLIST_THRESHOLD, validators=[MaxValueValidator(100)]
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.title

    @property
    def review_floor(self) -> int:
        return max(0, self.shortlist_threshold - REVIEW_BAND)


class Resume(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending"
        DONE = "done"
        FAILED = "failed"

    job = models.ForeignKey(Job, on_delete=models.CASCADE, related_name="resumes")
    filename = models.CharField(max_length=255)
    text = models.TextField(blank=True)
    text_hash = models.CharField(max_length=64, db_index=True, blank=True)
    # Filled by the AI: {"name": ..., "skills": [...], "years_experience": n, "education": [...], ...}
    profile = models.JSONField(default=dict, blank=True)
    embedding = models.JSONField(default=list, blank=True)

    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    error = models.TextField(blank=True)

    # Scores, 0-100
    score = models.FloatField(null=True, blank=True, db_index=True)
    skill_score = models.FloatField(null=True, blank=True)
    similarity_score = models.FloatField(null=True, blank=True)
    experience_score = models.FloatField(null=True, blank=True)
    matched_skills = models.JSONField(default=list, blank=True)
    missing_skills = models.JSONField(default=list, blank=True)
    reasons = models.JSONField(default=list, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-score", "created_at"]

    def __str__(self):
        return f"{self.filename} → {self.job}"

    @property
    def bucket(self) -> str:
        """shortlisted / review / rejected (by score vs the job's threshold), or failed / pending."""
        if self.status != self.Status.DONE or self.score is None:
            return self.status
        if self.score >= self.job.shortlist_threshold:
            return "shortlisted"
        if self.score >= self.job.review_floor:
            return "review"
        return "rejected"


class AICache(models.Model):
    """Caches AI results by (kind, hash of input) so the same resume/JD is never paid for twice."""

    kind = models.CharField(max_length=40)
    input_hash = models.CharField(max_length=64)
    model = models.CharField(max_length=80)
    result = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [("kind", "input_hash", "model")]
