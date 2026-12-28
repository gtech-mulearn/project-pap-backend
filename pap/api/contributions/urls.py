from django.urls import path

from pap.api.contributions import views

urlpatterns = [
    path("contributions", views.ContributionListView.as_view(), name="contributions"),
]
