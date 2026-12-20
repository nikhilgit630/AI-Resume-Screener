from django.urls import path

from . import web_views

urlpatterns = [
    path("", web_views.dashboard, name="dashboard"),
    path("jobs/", web_views.jobs, name="jobs"),
    path("jobs/<int:pk>/", web_views.job_detail, name="job_detail"),
    path("jobs/<int:pk>/threshold/", web_views.job_threshold, name="job_threshold"),
    path("jobs/<int:pk>/export.csv", web_views.job_export, name="job_export"),
    path("keys/", web_views.api_keys, name="api_keys"),
]
