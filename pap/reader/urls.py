from django.urls import path, re_path

from pap.reader import views

app_name = "reader"

urlpatterns = [
    path("settings", views.SettingsView.as_view(), name="settings"),
    path("codes", views.CodesView.as_view(), name="codes"),
    path("codes/confirm", views.ConfirmView.as_view(), name="codes-confirm"),
    path("me", views.MeView.as_view(), name="me"),
    path("sign-out", views.SignOutView.as_view(), name="sign-out"),
    re_path(r"^works/(?P<work_id>.+)/rating$", views.RatingView.as_view(), name="rating"),
    path("messages", views.MessagesView.as_view(), name="messages"),
]
