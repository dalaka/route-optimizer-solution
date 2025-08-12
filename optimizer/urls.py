from django.urls import path
from . import views


urlpatterns = [
    path("optimize-route/", views.optimize_route_view, name="optimize-route"),
    path("data-source/", views.data_source_view, name="data-source"),
]
