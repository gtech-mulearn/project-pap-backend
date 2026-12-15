from django.urls import path, re_path

from pap.api.declarations import views

urlpatterns = [
    path("affidavits", views.DeclarationListView.as_view(), name="affidavits"),
    re_path(
        r"^affidavits/(?P<affidavit_id>.+)$",
        views.DeclarationDetailView.as_view(),
        name="affidavit",
    ),
]
