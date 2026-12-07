"""All AI calls live here. The rest of the app never talks to Gemini directly.

Three things we ask the AI for:
  1. parse_job()       JD text     -> structured requirements (JSON)
  2. parse_resume()    resume text -> structured profile (JSON)
  3. judge_experience() JD + profile -> 0-100 score with reasons
plus embed(), which turns text into a vector for similarity search.

Every call is cached in the AICache table, keyed by a hash of the input,
so re-uploading the same resume costs nothing.

AI_MODE=fake swaps Gemini for a simple keyword-based stand-in. That lets you
run the app and the tests offline and for free.
"""
import hashlib
import json
import logging
import math
import re
from functools import lru_cache

from django.conf import settings
from pydantic import BaseModel, Field

from .models import AICache

log = logging.getLogger(__name__)


# --- Output schemas -----------------------------------------------------------
# Gemini's "structured output" mode is given these schemas and must return JSON
# matching them. Pydantic validates the result for us.

class JobRequirements(BaseModel):
    role: str = Field(description="Short role name, e.g. 'Backend Engineer'")
    required_skills: list[str] = Field(description="Must-have skills, lowercase, short names e.g. 'python', 'django'")
    nice_to_have_skills: list[str] = Field(default_factory=list)
    min_years_experience: float = Field(default=0)
    education: str = Field(default="", description="Required degree or field, empty if none")


class ResumeProfile(BaseModel):
    name: str = ""
    email: str = ""
    skills: list[str] = Field(description="All skills, lowercase, short names e.g. 'python', 'postgresql'")
    years_experience: float = Field(default=0, description="Total years of professional experience")
    current_title: str = ""
    education: list[str] = Field(default_factory=list)
    summary: str = Field(default="", description="2 sentence summary of the candidate")


class ExperienceJudgement(BaseModel):
    score: float = Field(ge=0, le=100, description="0-100: how well experience level and domain fit the job")
    reasons: list[str] = Field(description="2-4 short reasons, each under 20 words")


# --- Cache helper -------------------------------------------------------------

def _cached(kind: str, payload: str, model: str, compute):
    h = hashlib.sha256(payload.encode()).hexdigest()
    hit = AICache.objects.filter(kind=kind, input_hash=h, model=model).first()
    if hit:
        return hit.result
    result = compute()
    AICache.objects.get_or_create(kind=kind, input_hash=h, model=model, defaults={"result": result})
    return result


# --- Gemini backend -------------------------------------------------------------

@lru_cache(maxsize=1)
def _client():
    from google import genai

    if settings.GEMINI_USE_VERTEX:
        # On Cloud Run this uses the service account's identity: no API key needed.
        return genai.Client(vertexai=True, project=settings.GCP_PROJECT, location=settings.GCP_LOCATION)
    return genai.Client(api_key=settings.GEMINI_API_KEY)


def _gemini_json(prompt: str, schema: type[BaseModel]) -> dict:
    from google.genai import types

    resp = _client().models.generate_content(
        model=settings.GEMINI_MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=schema,
            temperature=0.1,  # low = more consistent, which we want for scoring
        ),
    )
    return schema.model_validate_json(resp.text).model_dump()


def _gemini_embed(text: str, task_type: str) -> list[float]:
    from google.genai import types

    resp = _client().models.embed_content(
        model=settings.GEMINI_EMBED_MODEL,
        contents=text[:8000],
        config=types.EmbedContentConfig(task_type=task_type, output_dimensionality=768),
    )
    return list(resp.embeddings[0].values)


# --- Fake backend (offline) --------------------------------------------------------

KNOWN_SKILLS = [
    "python", "django", "flask", "fastapi", "javascript", "typescript", "react", "node.js", "java",
    "spring", "go", "rust", "c++", "sql", "postgresql", "mysql", "mongodb", "redis", "docker",
    "kubernetes", "aws", "gcp", "azure", "terraform", "git", "linux", "rest", "graphql", "celery",
    "machine learning", "deep learning", "pytorch", "tensorflow", "pandas", "numpy", "nlp",
    "llm", "html", "css", "ci/cd", "kafka", "spark", "airflow", "excel", "tableau",
]


def _fake_skills(text: str) -> list[str]:
    low = text.lower()
    return [s for s in KNOWN_SKILLS if re.search(r"(?<![a-z])" + re.escape(s) + r"(?![a-z])", low)]


def _fake_years(text: str) -> float:
    nums = [float(n) for n in re.findall(r"(\d+(?:\.\d+)?)\s*\+?\s*(?:years|yrs)", text.lower())]
    return max(nums) if nums else 0.0


def _fake_embed(text: str, dim: int = 256) -> list[float]:
    """Bag-of-words hashed into a fixed-size vector. Crude, but it behaves like an embedding."""
    vec = [0.0] * dim
    for word in re.findall(r"[a-z][a-z0-9+.#]*", text.lower()):
        vec[int(hashlib.md5(word.encode()).hexdigest(), 16) % dim] += 1.0
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


# --- Public functions -------------------------------------------------------------

def _model_tag():
    return settings.GEMINI_MODEL if settings.AI_MODE == "gemini" else "fake"


def parse_job(description: str) -> dict:
    if settings.AI_MODE != "gemini":
        skills = _fake_skills(description)
        return JobRequirements(role="", required_skills=skills,
                               min_years_experience=_fake_years(description)).model_dump()
    prompt = (
        "Extract the hiring requirements from this job description. "
        "Normalise skill names to short lowercase forms (e.g. 'PostgreSQL' -> 'postgresql').\n\n"
        f"JOB DESCRIPTION:\n{description}"
    )
    return _cached("parse_job", description, _model_tag(), lambda: _gemini_json(prompt, JobRequirements))


def parse_resume(text: str) -> dict:
    if settings.AI_MODE != "gemini":
        email = re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", text)
        first_line = text.strip().splitlines()[0][:80] if text.strip() else ""
        return ResumeProfile(name=first_line, email=email.group(0) if email else "",
                             skills=_fake_skills(text), years_experience=_fake_years(text)).model_dump()
    prompt = (
        "Extract a structured profile from this resume. Normalise skill names to short lowercase "
        "forms. Estimate total professional years of experience from the work history dates.\n\n"
        f"RESUME:\n{text[:20000]}"
    )
    return _cached("parse_resume", text, _model_tag(), lambda: _gemini_json(prompt, ResumeProfile))


def judge_experience(job_description: str, requirements: dict, profile: dict) -> dict:
    if settings.AI_MODE != "gemini":
        need = requirements.get("min_years_experience") or 0
        have = profile.get("years_experience") or 0
        score = 100 if need == 0 else min(100, round(100 * have / need))
        return {"score": score, "reasons": [f"{have:g} years experience vs {need:g} required"]}
    prompt = (
        "You are an experienced technical recruiter. Judge how well this candidate's experience "
        "level, seniority and domain fit the job. Ignore exact skill keyword matching (scored "
        "separately). Be strict and fair; don't consider name, gender, age or nationality.\n\n"
        f"JOB:\n{job_description[:6000]}\n\nREQUIREMENTS:\n{json.dumps(requirements)}\n\n"
        f"CANDIDATE:\n{json.dumps(profile)}"
    )
    payload = job_description + json.dumps(requirements, sort_keys=True) + json.dumps(profile, sort_keys=True)
    return _cached("judge", payload, _model_tag(), lambda: _gemini_json(prompt, ExperienceJudgement))


def embed(text: str, task_type: str = "SEMANTIC_SIMILARITY") -> list[float]:
    if settings.AI_MODE != "gemini":
        return _fake_embed(text)
    return _cached(f"embed:{task_type}", text, settings.GEMINI_EMBED_MODEL,
                   lambda: _gemini_embed(text, task_type))
