from django.urls import path

from pap.api.observations import views

urlpatterns = [
    path("observations", views.ObservationListView.as_view(), name="observations"),
]
