from django.contrib import admin
from .models import Incidencia

@admin.register(Incidencia)
class IncidenciaAdmin(admin.ModelAdmin):
    list_display = ("rut", "rol", "estado", "creado_en", "creado_por")
    list_filter = ("estado", "rol", "creado_en")
    search_fields = ("rut", "observacion", "correo")
