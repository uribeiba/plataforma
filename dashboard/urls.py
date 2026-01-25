from django.urls import path
from . import views
from . import views_anticonejo

urlpatterns = [
    path("", views.dashboard_home, name="dashboard_home"),

    # Exportaciones
    path("export/csv/", views.export_ventas_csv, name="export_ventas_csv"),
    path("export/excel/", views.export_ventas_excel, name="export_ventas_excel"),
    path("validar-compra/", views.validar_compra_rut, name="validar_compra_rut"),
    path("incidencias/crear/", views.crear_incidencia, name="crear_incidencia"),
    path("validar-compra/pdf/", views.validar_compra_pdf, name="validar_compra_pdf"),
    
        # ✅ NUEVO: imprimir seleccionados (por tickets)
    path("anticonejo/", views_anticonejo.anticonejo_list, name="anticonejo_list"),
    path("anticonejo/liberar/<int:tomado_id>/", views_anticonejo.anticonejo_liberar, name="anticonejo_liberar"),
    path("anticonejo/liberar-sesion/<int:sessionid>/", views_anticonejo.anticonejo_liberar_sesion, name="anticonejo_liberar_sesion"),
    path("anticonejo/liberar-seleccionados/", views_anticonejo.anticonejo_liberar_seleccionados, name="anticonejo_liberar_seleccionados"),
    path("anticonejo/liberar-criticos/", views_anticonejo.anticonejo_liberar_criticos, name="anticonejo_liberar_criticos"),
    path("anticonejo/liberar-masivo/", views_anticonejo.anticonejo_liberar_masivo, name="anticonejo_liberar_masivo"),





    

]
