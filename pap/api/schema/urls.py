from django.urls import path

from pap.api.schema import views

urlpatterns = [
    path("schema", views.SchemaView.as_view(), name="schema"),
]
