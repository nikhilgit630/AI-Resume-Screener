from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .api_views import JobViewSet, health, overview

router = DefaultRouter()
router.register("jobs", JobViewSet, basename="job")

urlpatterns = [
    path("health/", health, name="health"),
    path("stats/", overview, name="api_stats"),
    path("", include(router.urls)),
]
