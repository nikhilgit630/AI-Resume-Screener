"""Counts and summaries for the dashboard and the API.

Each resume falls in one bucket, decided by its score and its job's shortlist threshold:

    shortlisted   score >= threshold
    review        threshold - REVIEW_BAND <= score < threshold
    rejected      score below that
    failed        couldn't be read or scored

All counting happens in the database (one query per summary), so it stays fast
as the number of resumes grows.
"""
from django.db.models import Avg, Count, F, Max, Q

from .models import REVIEW_BAND, Job, Resume

BUCKETS = ["shortlisted", "review", "rejected", "failed"]
BUCKET_LABELS = {"shortlisted": "Shortlisted", "review": "Review", "rejected": "Rejected", "failed": "Failed"}


def bucket_filters(prefix: str = "", threshold=None) -> dict[str, Q]:
    """Q filters for each bucket.

    prefix:    "" when filtering Resume rows, "resumes__" when counting from Job rows.
    threshold: the expression for the job's threshold, relative to the model being queried.
    """
    t = threshold if threshold is not None else F("job__shortlist_threshold")
    done = Q(**{f"{prefix}status": Resume.Status.DONE})
    return {
        "shortlisted": done & Q(**{f"{prefix}score__gte": t}),
        "review": done & Q(**{f"{prefix}score__lt": t, f"{prefix}score__gte": t - REVIEW_BAND}),
        "rejected": done & Q(**{f"{prefix}score__lt": t - REVIEW_BAND}),
        "failed": Q(**{f"{prefix}status": Resume.Status.FAILED}),
    }


def jobs_with_counts(qs=None):
    """Jobs annotated with total, shortlisted, review, rejected, failed, avg_score, top_score."""
    qs = qs if qs is not None else Job.objects.all()
    filters = bucket_filters("resumes__", F("shortlist_threshold"))
    done = Q(resumes__status=Resume.Status.DONE)
    return qs.annotate(
        total=Count("resumes"),
        **{name: Count("resumes", filter=q) for name, q in filters.items()},
        avg_score=Avg("resumes__score", filter=done),
        top_score=Max("resumes__score", filter=done),
    )


def resume_counts(qs) -> dict:
    """Bucket counts + average score for a Resume queryset."""
    done = Q(status=Resume.Status.DONE)
    agg = qs.aggregate(
        total=Count("id"),
        **{name: Count("id", filter=q) for name, q in bucket_filters().items()},
        avg_score=Avg("score", filter=done),
    )
    agg["screened"] = agg["shortlisted"] + agg["review"] + agg["rejected"]
    agg["shortlist_rate"] = round(100 * agg["shortlisted"] / agg["screened"]) if agg["screened"] else 0
    return agg


def filter_bucket(qs, bucket: str):
    """Narrow a Resume queryset to one bucket."""
    return qs.filter(bucket_filters()[bucket])


def score_histogram(qs, bins: int = 10) -> list[dict]:
    """Number of scored resumes in each 10-point band: 0-9, 10-19, ..., 90-100."""
    width = 100 // bins
    counts = [0] * bins
    for score in qs.filter(status=Resume.Status.DONE, score__isnull=False).values_list("score", flat=True):
        counts[min(int(score // width), bins - 1)] += 1
    return [
        {"low": i * width, "high": 100 if i == bins - 1 else (i + 1) * width - 1, "count": c}
        for i, c in enumerate(counts)
    ]


def overview(user) -> dict:
    """Everything the dashboard home page shows, for one user."""
    resumes = Resume.objects.filter(job__owner=user)
    counts = resume_counts(resumes)
    hist = score_histogram(resumes)
    peak = max((b["count"] for b in hist), default=0)
    axis_max = max(2, peak + peak % 2)  # even, so the mid gridline is a whole number
    return {
        "counts": counts,
        "job_count": Job.objects.filter(owner=user).count(),
        "histogram": hist,
        "histogram_max": axis_max,
        "histogram_mid": axis_max // 2,
        "top_candidates": resumes.filter(status=Resume.Status.DONE, score__isnull=False)
        .select_related("job").order_by("-score")[:6],
    }
