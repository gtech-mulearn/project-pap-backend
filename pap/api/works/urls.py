from django.urls import path, re_path

from pap.api.works import views

urlpatterns = [
    path("works", views.WorkListView.as_view(), name="works"),
    # Before the work itself: a work ID may hold "/".
    re_path(r"^works/(?P<work_id>.+)/rating$", views.WorkRatingView.as_view(), name="work-rating"),
    re_path(r"^works/(?P<work_id>.+)$", views.WorkDetailView.as_view(), name="work"),
]
