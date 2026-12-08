from django.urls import path, re_path

from pap.api.promises import views

urlpatterns = [
    path("promises", views.PromiseListView.as_view(), name="promises"),
    re_path(r"^promises/(?P<promise_id>.+)$", views.PromiseDetailView.as_view(), name="promise"),
]
