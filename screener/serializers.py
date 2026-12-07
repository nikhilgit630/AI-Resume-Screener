from rest_framework import serializers

from .models import Job, Resume


class JobSerializer(serializers.ModelSerializer):
    resume_count = serializers.IntegerField(source="resumes.count", read_only=True)

    class Meta:
        model = Job
        fields = ["id", "title", "description", "requirements", "resume_count", "created_at"]
        read_only_fields = ["requirements", "created_at"]


class ResumeSerializer(serializers.ModelSerializer):
    candidate = serializers.SerializerMethodField()

    class Meta:
        model = Resume
        fields = [
            "id", "filename", "status", "error", "candidate", "score", "skill_score",
            "similarity_score", "experience_score", "matched_skills", "missing_skills",
            "reasons", "created_at",
        ]

    def get_candidate(self, obj):
        p = obj.profile or {}
        return {k: p.get(k) for k in ("name", "email", "current_title", "years_experience", "skills")}


class UploadSerializer(serializers.Serializer):
    files = serializers.ListField(child=serializers.FileField(), allow_empty=False, max_length=20)
