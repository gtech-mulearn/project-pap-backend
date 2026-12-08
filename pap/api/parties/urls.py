from django.urls import path, re_path

from pap.api.parties import views

urlpatterns = [
    path("parties", views.PartyListView.as_view(), name="parties"),
    # Party IDs contain "/" (pap-party:in/inc), so this route takes the rest of the path.
    re_path(r"^parties/(?P<party_id>.+)$", views.PartyDetailView.as_view(), name="party"),
]
