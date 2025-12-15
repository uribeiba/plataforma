import csv
from django.http import HttpResponse
from django.shortcuts import render
from openpyxl import Workbook

from .services import metrics
from usuarios.decorators import rol_requerido


def _get_params(request):
    """
    Normaliza filtros GET y asegura llaves existentes para template/export.
    OJO: metrics.py ya vuelve a normalizar internamente, pero aquí dejamos
    todo ordenado para template y URLs.
    """
    return {
        "from": (request.GET.get("from") or "").strip(),
        "to": (request.GET.get("to") or "").strip(),
        "agencia": (request.GET.get("agencia") or "").strip(),
        "ori": (request.GET.get("ori") or "").strip(),
        "des": (request.GET.get("des") or "").strip(),
    }


@rol_requerido("BI")
def dashboard_home(request):
    params = _get_params(request)

    # KPIs globales (sin filtros)
    kpi_hoy = metrics.ventas_hoy()
    kpi_7d = metrics.ventas_ultimos_7_dias()
    kpi_mes = metrics.ventas_mes_actual()

    # KPIs filtrados
    k = metrics.kpis_filtrados(params) or {}

    # Canal filtrado (WEB vs AGENCIA)
    canales_filtrados = metrics.ventas_por_canal(params) or []

    def _to_int(v, default=0):
        try:
            return int(v)
        except (TypeError, ValueError):
            return default

    total_canal = sum(_to_int(c.get("total", 0)) for c in canales_filtrados) or 0

    web_total = next(
        (_to_int(c.get("total", 0)) for c in canales_filtrados if (c.get("canal") or "").upper() == "WEB"),
        0,
    )
    agencia_total = next(
        (_to_int(c.get("total", 0)) for c in canales_filtrados if (c.get("canal") or "").upper() == "AGENCIA"),
        0,
    )

    web_pct = round((web_total / total_canal) * 100, 1) if total_canal else 0
    agencia_pct = round((agencia_total / total_canal) * 100, 1) if total_canal else 0

    # Donut series (segura)
    canales_series = []
    for c in canales_filtrados:
        canal = (c.get("canal") or "").upper() or "OTRO"
        canales_series.append(
            {
                "canal": canal,
                "total": _to_int(c.get("total", 0)),
                "cantidad": _to_int(c.get("cantidad", 0)),
            }
        )

    ctx = {
        # globales
        "kpi_hoy": kpi_hoy,
        "kpi_7d": kpi_7d,
        "kpi_mes": kpi_mes,
        "db_status": metrics.db_status(),

        # filtros (para formulario + export links)
        "filters": params,

        # filtrados
        "total_filtrado": _to_int(k.get("total_monto", 0)),
        "clientes_unicos": _to_int(k.get("clientes_unicos", 0)),
        "boletos_unicos": _to_int(k.get("boletos_unicos", 0)),

        # KPIs ejecutivos canal
        "web_total": web_total,
        "agencia_total": agencia_total,
        "web_pct": web_pct,
        "agencia_pct": agencia_pct,

        # serie + tabla filtradas
        "series": metrics.series_ventas(params),
        "ultimas": metrics.ultimas_ventas_filtradas(params, 50),

        # tops filtrados
        "top_rutas": metrics.top_rutas(params, 10),
        "top_agencias": metrics.top_agencias(params, 10),
        "top_usuarios": metrics.top_usuarios(params, 10),

        # canal filtrado (para tabla + donut)
        "canales": canales_filtrados,
        "canales_series": canales_series,

        # global 30 días (por ahora)
        "top_clientes": metrics.top_clientes_30_dias(10),
        "clientes_recompra": metrics.clientes_con_recompra_30_dias(),
        "tasa_recompra": metrics.tasa_recompra_30_dias(),
    }

    return render(request, "dashboard/index.html", ctx)


def export_ventas_csv(request):
    """
    Exporta respetando filtros (si vienen).
    """
    params = _get_params(request)
    rows = metrics.ultimas_ventas_filtradas(params, 10000)

    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="ventas_cejer_filtradas.csv"'

    # BOM opcional para Excel (evita problemas de acentos)
    response.write("\ufeff")

    writer = csv.writer(response)
    writer.writerow(
        [
            "ID",
            "Fecha",
            "Hora",
            "Origen",
            "Destino",
            "Viaje",
            "Asiento",
            "Monto",
            "Agencia",
            "Usuario",
        ]
    )

    for r in rows:
        writer.writerow(r)

    return response


def export_ventas_excel(request):
    """
    Exporta respetando filtros (si vienen).
    """
    params = _get_params(request)
    rows = metrics.ultimas_ventas_filtradas(params, 10000)

    wb = Workbook()
    ws = wb.active
    ws.title = "Ventas"

    headers = [
        "ID",
        "Fecha",
        "Hora",
        "Origen",
        "Destino",
        "Viaje",
        "Asiento",
        "Monto",
        "Agencia",
        "Usuario",
    ]
    ws.append(headers)

    for r in rows:
        ws.append(list(r))

    response = HttpResponse(
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    response["Content-Disposition"] = 'attachment; filename="ventas_cejer_filtradas.xlsx"'

    wb.save(response)
    return response
