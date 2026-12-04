from django.urls import re_path

from pap.api.records import views

urlpatterns = [
    re_path(r"^records/(?P<hash12>[0-9a-f]{12})$", views.RecordView.as_view(), name="record"),
]
