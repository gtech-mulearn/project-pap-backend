from django.urls import path

from pap.api.people import views

urlpatterns = [
    path("people", views.PersonListView.as_view(), name="people"),
    path("people/<str:person_id>", views.PersonDetailView.as_view(), name="person"),
]
