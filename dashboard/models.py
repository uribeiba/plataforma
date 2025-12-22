from django.db import models
from django.contrib.auth import get_user_model

User = get_user_model()


class Incidencia(models.Model):
    ESTADOS = (
        ("PENDIENTE", "Pendiente"),
        ("RESUELTA", "Resuelta"),
    )

    rut = models.CharField(max_length=12, db_index=True)
    rol = models.CharField(max_length=20, blank=True)
    resumen = models.TextField(blank=True)   # texto copiado del modal
    observacion = models.TextField(blank=True)

    correo = models.EmailField(blank=True)
    telefono = models.CharField(max_length=30, blank=True)

    estado = models.CharField(max_length=10, choices=ESTADOS, default="PENDIENTE")

    creado_por = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL)
    creado_en = models.DateTimeField(auto_now_add=True)
    actualizado_en = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.rut} - {self.estado}"
