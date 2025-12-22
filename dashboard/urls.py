from django.urls import path
from . import views

urlpatterns = [
    path("", views.dashboard_home, name="dashboard_home"),

    # Exportaciones
    path("export/csv/", views.export_ventas_csv, name="export_ventas_csv"),
    path("export/excel/", views.export_ventas_excel, name="export_ventas_excel"),
    path("validar-compra/", views.validar_compra_rut, name="validar_compra_rut"),
    path("incidencias/crear/", views.crear_incidencia, name="crear_incidencia"),
    path("validar-compra/pdf/", views.validar_compra_pdf, name="validar_compra_pdf"),
    
        # ✅ NUEVO: imprimir seleccionados (por tickets)
    path("validar-compra/imprimir-seleccionados/", views.imprimir_seleccionados, name="imprimir_seleccionados"),

]
