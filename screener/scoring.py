"""Pure scoring maths. No database, no AI, so it's easy to unit test.

final = 50% skill overlap + 30% embedding similarity + 20% LLM experience judgement
"""
import math

from django.conf import settings

# Common ways the same skill gets written. Extend this as you find more.
SYNONYMS = {
    "postgres": "postgresql", "js": "javascript", "ts": "typescript", "node": "node.js",
    "nodejs": "node.js", "k8s": "kubernetes", "google cloud": "gcp", "golang": "go",
    "drf": "django rest framework", "ml": "machine learning", "reactjs": "react",
}


def normalise(skill: str) -> str:
    s = skill.strip().lower()
    return SYNONYMS.get(s, s)


def skill_overlap(required: list[str], nice: list[str], candidate: list[str]) -> tuple[float, list, list]:
    """Score 0-100. Required skills count fully; nice-to-haves add a small bonus."""
    have = {normalise(s) for s in candidate}
    req = list(dict.fromkeys(normalise(s) for s in required))
    nice_n = list(dict.fromkeys(normalise(s) for s in nice))

    matched = [s for s in req if s in have]
    missing = [s for s in req if s not in have]
    base = 100.0 * len(matched) / len(req) if req else 100.0
    bonus = 10.0 * sum(s in have for s in nice_n) / len(nice_n) if nice_n else 0.0
    matched += [s for s in nice_n if s in have]
    return min(100.0, base + bonus), matched, missing


def cosine(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def similarity_score(a: list[float], b: list[float]) -> float:
    """Cosine similarity of text embeddings rarely goes below ~0.4 even for unrelated text,
    so we stretch the useful range [0.4, 0.9] onto 0-100."""
    c = cosine(a, b)
    return max(0.0, min(100.0, (c - 0.4) / 0.5 * 100))


def combine(skill: float, similarity: float, experience: float) -> float:
    w = settings.SCORE_WEIGHTS
    return round(w["skills"] * skill + w["similarity"] * similarity + w["experience"] * experience, 1)
