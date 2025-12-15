from django.contrib import admin
from django.urls import path, include

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", include("dashboard.urls")),
    
        # auth / usuarios
    path("", include("usuarios.urls")),
]
