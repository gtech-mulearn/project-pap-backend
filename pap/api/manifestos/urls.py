from django.urls import path, re_path

from pap.api.manifestos import views

urlpatterns = [
    path("manifestos", views.ManifestoListView.as_view(), name="manifestos"),
    re_path(
        r"^manifestos/(?P<manifesto_id>.+)$",
        views.ManifestoDetailView.as_view(),
        name="manifesto",
    ),
]
