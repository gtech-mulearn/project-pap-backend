from django.urls import path, re_path

from pap.api.works import views

urlpatterns = [
    path("works", views.WorkListView.as_view(), name="works"),
    re_path(r"^works/(?P<work_id>.+)$", views.WorkDetailView.as_view(), name="work"),
]
