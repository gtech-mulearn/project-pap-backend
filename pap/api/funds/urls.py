from django.urls import path

from pap.api.funds import views

urlpatterns = [
    path("funds", views.FundsView.as_view(), name="funds"),
    path("loans", views.LoansView.as_view(), name="loans"),
]
