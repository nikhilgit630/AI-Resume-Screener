from rest_framework import serializers

from .models import Job, Resume
from .stats import BUCKETS


class JobSerializer(serializers.ModelSerializer):
    resume_count = serializers.IntegerField(source="resumes.count", read_only=True)
    shortlist_threshold = serializers.IntegerField(min_value=0, max_value=100, required=False)
    counts = serializers.SerializerMethodField()

    class Meta:
        model = Job
        fields = ["id", "title", "description", "requirements", "shortlist_threshold",
                  "resume_count", "counts", "created_at"]
        read_only_fields = ["requirements", "created_at"]

    def get_counts(self, obj):
        # Present when the queryset came from stats.jobs_with_counts().
        if not hasattr(obj, "shortlisted"):
            return None
        avg = obj.avg_score
        return {**{b: getattr(obj, b) for b in BUCKETS}, "total": obj.total,
                "avg_score": round(avg, 1) if avg is not None else None}


class ResumeSerializer(serializers.ModelSerializer):
    candidate = serializers.SerializerMethodField()
    bucket = serializers.CharField(read_only=True)

    class Meta:
        model = Resume
        fields = [
            "id", "filename", "status", "bucket", "error", "candidate", "score", "skill_score",
            "similarity_score", "experience_score", "matched_skills", "missing_skills",
            "reasons", "created_at",
        ]

    def get_candidate(self, obj):
        p = obj.profile or {}
        return {k: p.get(k) for k in ("name", "email", "current_title", "years_experience", "skills")}


class UploadSerializer(serializers.Serializer):
    files = serializers.ListField(child=serializers.FileField(), allow_empty=False, max_length=20)


class ShortlistQuerySerializer(serializers.Serializer):
    """Validates ?top=&min_score=&bucket= so bad input gives a 400, not a 500."""

    top = serializers.IntegerField(min_value=1, max_value=100, default=10)
    min_score = serializers.FloatField(min_value=0, max_value=100, default=0)
    bucket = serializers.ChoiceField(choices=["shortlisted", "review", "rejected"], required=False)


class ThresholdSerializer(serializers.Serializer):
    shortlist_threshold = serializers.IntegerField(min_value=0, max_value=100)
