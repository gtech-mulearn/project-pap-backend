"""API, staff and health routes."""

from django.urls import include, path

from pap.common import health

urlpatterns = [
    path("health/", health.live, name="health-live"),
    path("health/ready/", health.ready, name="health-ready"),
    path("api/v1/", include("pap.api.urls")),
    path("staff/v1/", include("pap.staff.urls")),
]

# Unknown addresses and crashes answer in the standard JSON shape (no HTML pages).
handler400 = "pap.util.response.handle_400"
handler403 = "pap.util.response.handle_403"
handler404 = "pap.util.response.handle_404"
handler500 = "pap.util.response.handle_500"
