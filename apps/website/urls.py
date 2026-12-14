from django.urls import path

from . import views

app_name = "website"

urlpatterns = [
    path("", views.home, name="home"),
    path("projects/<uuid:pk>/", views.project_page, name="project"),
    path("projects/<uuid:pk>/image/", views.project_image, name="project_image"),
]
