from django.urls import path

from pap.api.reports import views

urlpatterns = [
    path("reports", views.ReportCreateView.as_view(), name="reports"),
]
