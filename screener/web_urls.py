from django.urls import path

from . import web_views

urlpatterns = [
    path("", web_views.dashboard, name="dashboard"),
    path("jobs/<int:pk>/", web_views.job_detail, name="job_detail"),
    path("keys/", web_views.api_keys, name="api_keys"),
]
