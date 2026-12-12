"""Public REST API (Django REST Framework)."""
from django.conf import settings
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from . import services
from .models import Job
from .serializers import JobSerializer, ResumeSerializer, UploadSerializer


@api_view(["GET"])
@permission_classes([AllowAny])
def health(request):
    return Response({"status": "ok", "ai_mode": settings.AI_MODE})


class JobViewSet(mixins.CreateModelMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin,
                 mixins.DestroyModelMixin, viewsets.GenericViewSet):
    """
    POST   /api/jobs/                     create a job from a JD (AI extracts requirements)
    GET    /api/jobs/                     list your jobs
    GET    /api/jobs/{id}/                one job
    DELETE /api/jobs/{id}/                delete it
    POST   /api/jobs/{id}/resumes/        upload resumes (multipart, field "files", repeatable)
    GET    /api/jobs/{id}/shortlist/?top=10&min_score=0   ranked candidates
    """

    serializer_class = JobSerializer
    parser_classes = [JSONParser, MultiPartParser, FormParser]

    def get_queryset(self):
        # Each user only ever sees their own jobs.
        return Job.objects.filter(owner=self.request.user)

    def perform_create(self, serializer):
        d = serializer.validated_data
        serializer.instance = services.create_job(self.request.user, d["title"], d["description"])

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
        top = min(int(request.query_params.get("top", 10)), 100)
        min_score = float(request.query_params.get("min_score", 0))
        qs = job.resumes.filter(status="done", score__gte=min_score).order_by("-score")[:top]
        return Response({"job": job.title, "requirements": job.requirements,
                         "candidates": ResumeSerializer(qs, many=True).data})
