from django.contrib import admin
from django.urls import path, include

# config/urls.py
urlpatterns = [
    path("admin/", admin.site.urls),
    path("", include("dashboard.urls")),
    path("auth/", include("usuarios.urls")),
]
