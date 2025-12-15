from django.urls import path
from . import views

urlpatterns = [
    path("", views.dashboard_home, name="dashboard_home"),

    # Exportaciones
    path("export/csv/", views.export_ventas_csv, name="export_ventas_csv"),
    path("export/excel/", views.export_ventas_excel, name="export_ventas_excel"),
]
