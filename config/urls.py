"""API and health routes. /api/v1/ arrives in P11."""

from django.urls import path

from pap.common import health

urlpatterns = [
    path("health/", health.live, name="health-live"),
    path("health/ready/", health.ready, name="health-ready"),
]
