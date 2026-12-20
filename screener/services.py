"""The pipeline: glue between HTTP views and the AI/scoring modules.

Views stay thin; all the "business logic" lives here, so the API and the web
dashboard share exactly the same code.
"""
import hashlib
import logging

from django.conf import settings

from . import ai, scoring
from .extract import ExtractionError, extract_text
from .models import DEFAULT_SHORTLIST_THRESHOLD, Job, Resume

log = logging.getLogger(__name__)


def create_job(owner, title: str, description: str, shortlist_threshold: int = DEFAULT_SHORTLIST_THRESHOLD) -> Job:
    job = Job(owner=owner, title=title, description=description, shortlist_threshold=shortlist_threshold)
    job.requirements = ai.parse_job(description)
    job.embedding = ai.embed(description)
    job.save()
    return job


def add_resume(job: Job, filename: str, data: bytes) -> Resume:
    resume = Resume.objects.create(job=job, filename=filename[:255])
    try:
        if len(data) > settings.MAX_RESUME_BYTES:
            raise ExtractionError(f"File too large (max {settings.MAX_RESUME_BYTES // 1024 // 1024} MB)")
        resume.text = extract_text(filename, data)
        resume.text_hash = hashlib.sha256(resume.text.encode()).hexdigest()
        resume.profile = ai.parse_resume(resume.text)
        resume.embedding = ai.embed(resume.text)
        score_resume(resume)
        resume.status = Resume.Status.DONE
    except Exception as exc:
        log.exception("Failed to process %s", filename)
        resume.status = Resume.Status.FAILED
        resume.error = str(exc)[:1000]
    resume.save()
    return resume


def score_resume(resume: Resume) -> None:
    job = resume.job
    req = job.requirements
    skill, matched, missing = scoring.skill_overlap(
        req.get("required_skills", []), req.get("nice_to_have_skills", []), resume.profile.get("skills", [])
    )
    similarity = scoring.similarity_score(job.embedding, resume.embedding)
    judgement = ai.judge_experience(job.description, req, resume.profile)

    resume.skill_score = round(skill, 1)
    resume.similarity_score = round(similarity, 1)
    resume.experience_score = float(judgement["score"])
    resume.score = scoring.combine(skill, similarity, resume.experience_score)
    resume.matched_skills = matched
    resume.missing_skills = missing
    resume.reasons = judgement["reasons"]
