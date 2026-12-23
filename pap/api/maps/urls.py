from django.urls import path

from pap.api.maps import views

urlpatterns = [
    path("config", views.MapConfigView.as_view(), name="map-config"),
    path("shapes", views.MapShapesView.as_view(), name="map-shapes"),
    path("pins/<str:pin>", views.MapPinView.as_view(), name="map-pin"),
]
