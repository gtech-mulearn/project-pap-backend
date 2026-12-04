from django.urls import path

from pap.api.parties import views

urlpatterns = [
    path("parties", views.PartyListView.as_view(), name="parties"),
    path("parties/<str:party_id>", views.PartyDetailView.as_view(), name="party"),
]
