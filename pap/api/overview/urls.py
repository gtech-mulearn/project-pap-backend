from django.urls import path

from pap.api.overview import views

urlpatterns = [
    path("overview", views.OverviewView.as_view(), name="overview"),
]
