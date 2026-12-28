from django.urls import path

from pap.api.releases import views

urlpatterns = [
    path("releases", views.ReleaseListView.as_view(), name="releases"),
]
