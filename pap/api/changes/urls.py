from django.urls import path

from pap.api.changes import views

urlpatterns = [
    path("changes", views.ChangeListView.as_view(), name="changes"),
]
