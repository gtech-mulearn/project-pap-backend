from django.urls import path

from pap.api.reconcile import views

urlpatterns = [
    path("reconcile", views.ReconcileView.as_view(), name="reconcile"),
]
