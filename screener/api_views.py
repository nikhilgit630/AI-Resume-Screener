"""Public REST API (Django REST Framework)."""
from django.conf import settings
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from . import services, stats
from .models import Job
from .serializers import JobSerializer, ResumeSerializer, ShortlistQuerySerializer, ThresholdSerializer, UploadSerializer


@api_view(["GET"])
@permission_classes([AllowAny])
def health(request):
    return Response({"status": "ok", "ai_mode": settings.AI_MODE})


@api_view(["GET"])
def overview(request):
    """GET /api/stats/  totals across all your jobs: counts per bucket, average score, score histogram."""
    data = stats.overview(request.user)
    return Response({
        "jobs": data["job_count"],
        "resumes": data["counts"],
        "score_histogram": data["histogram"],
        "top_candidates": ResumeSerializer(data["top_candidates"], many=True).data,
    })


class JobViewSet(mixins.CreateModelMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin,
                 mixins.DestroyModelMixin, viewsets.GenericViewSet):
    """
    POST   /api/jobs/                     create a job from a JD (AI extracts requirements)
    GET    /api/jobs/                     list your jobs
    GET    /api/jobs/{id}/                one job (with counts per bucket)
    PATCH  /api/jobs/{id}/                change {"shortlist_threshold": 0-100}
    DELETE /api/jobs/{id}/                delete it
    POST   /api/jobs/{id}/resumes/        upload resumes (multipart, field "files", repeatable)
    GET    /api/jobs/{id}/shortlist/?top=10&min_score=0&bucket=shortlisted   ranked candidates

    Buckets: shortlisted (score >= threshold), review (within 20 points below), rejected (lower).
    """

    serializer_class = JobSerializer
    parser_classes = [JSONParser, MultiPartParser, FormParser]

    def get_queryset(self):
        # Each user only ever sees their own jobs.
        return stats.jobs_with_counts(Job.objects.filter(owner=self.request.user))

    def perform_create(self, serializer):
        d = serializer.validated_data
        extra = {"shortlist_threshold": d["shortlist_threshold"]} if "shortlist_threshold" in d else {}
        serializer.instance = services.create_job(self.request.user, d["title"], d["description"], **extra)

    def partial_update(self, request, pk=None):
        # Only the threshold is editable: changing the JD would need re-parsing and re-scoring.
        job = self.get_object()
        body = ThresholdSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        job.shortlist_threshold = body.validated_data["shortlist_threshold"]
        job.save(update_fields=["shortlist_threshold"])
        return Response(self.get_serializer(self.get_queryset().get(pk=job.pk)).data)

    @action(detail=True, methods=["post"])
    def resumes(self, request, pk=None):
        job = self.get_object()
        upload = UploadSerializer(data={"files": request.FILES.getlist("files")})
        upload.is_valid(raise_exception=True)
        results = [services.add_resume(job, f.name, f.read()) for f in upload.validated_data["files"]]
        return Response(ResumeSerializer(results, many=True).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["get"])
    def shortlist(self, request, pk=None):
        job = self.get_object()
        params = ShortlistQuerySerializer(data=request.query_params)
        params.is_valid(raise_exception=True)
        p = params.validated_data
        qs = job.resumes.filter(status="done", score__gte=p["min_score"])
        if p.get("bucket"):
            qs = stats.filter_bucket(qs, p["bucket"])
        qs = qs.order_by("-score")[: p["top"]]
        return Response({"job": job.title, "requirements": job.requirements,
                         "shortlist_threshold": job.shortlist_threshold,
                         "counts": stats.resume_counts(job.resumes.all()),
                         "candidates": ResumeSerializer(qs, many=True).data})
