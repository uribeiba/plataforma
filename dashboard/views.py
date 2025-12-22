import csv
from django.http import HttpResponse
from django.shortcuts import render
from openpyxl import Workbook

from .services import metrics
from usuarios.decorators import rol_requerido
from dashboard.services.metrics import ayuda_buscar_por_rut

from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect
from dashboard.models import Incidencia

from django.utils import timezone
from .pdf import render_pdf_from_template

from django.views.decorators.http import require_POST


def _get_params(request):
    """
    Normaliza filtros GET y asegura llaves existentes para template/export.
    """
    return {
        "from": (request.GET.get("from") or "").strip(),
        "to": (request.GET.get("to") or "").strip(),
        "agencia": (request.GET.get("agencia") or "").strip(),
        "ori": (request.GET.get("ori") or "").strip(),
        "des": (request.GET.get("des") or "").strip(),
    }


def _normalize_fila_for_template(f: dict) -> dict:
    """
    Garantiza que el template NUNCA reviente por keys inexistentes.
    Además crea ticket_print:
    - ticket si existe
    - si no, num_transaccion (para poder seleccionar/imprimir)
    """
    if not isinstance(f, dict):
        return f

    # Asegurar keys (aunque no existan en origen)
    for k in [
        "fuente", "rol",
        "fecha_venta", "hora_venta",
        "rutcomprador", "nomcomprador",
        "rutpasajero",
        "origen", "destino",
        "fecha_salida", "hora_salida",
        "asiento", "cod_viaje",
        "formapago", "tipopago",
        "num_transaccion",
        "ticket", "no_pago",
    ]:
        f.setdefault(k, None)

    # ✅ campo seguro para el template
    ticket = (f.get("ticket") or "")
    num_tx = (f.get("num_transaccion") or "")

    # Normalizar a string (por si vienen ints)
    ticket = str(ticket).strip() if ticket else ""
    num_tx = str(num_tx).strip() if num_tx else ""

    f["ticket_print"] = ticket or num_tx  # <- aquí está la magia
    return f


@rol_requerido("BI")
def dashboard_home(request):
    params = _get_params(request)

    kpi_hoy = metrics.ventas_hoy()
    kpi_7d = metrics.ventas_ultimos_7_dias()
    kpi_mes = metrics.ventas_mes_actual()

    k = metrics.kpis_filtrados(params) or {}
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
        "kpi_hoy": kpi_hoy,
        "kpi_7d": kpi_7d,
        "kpi_mes": kpi_mes,
        "db_status": metrics.db_status(),
        "filters": params,

        "total_filtrado": _to_int(k.get("total_monto", 0)),
        "clientes_unicos": _to_int(k.get("clientes_unicos", 0)),
        "boletos_unicos": _to_int(k.get("boletos_unicos", 0)),

        "web_total": web_total,
        "agencia_total": agencia_total,
        "web_pct": web_pct,
        "agencia_pct": agencia_pct,

        "series": metrics.series_ventas(params),
        "ultimas": metrics.ultimas_ventas_filtradas(params, 50),

        "top_rutas": metrics.top_rutas(params, 10),
        "top_agencias": metrics.top_agencias(params, 10),
        "top_usuarios": metrics.top_usuarios(params, 10),

        "canales": canales_filtrados,
        "canales_series": canales_series,

        "top_clientes": metrics.top_clientes_30_dias(10),
        "clientes_recompra": metrics.clientes_con_recompra_30_dias(),
        "tasa_recompra": metrics.tasa_recompra_30_dias(),
    }

    return render(request, "dashboard/index.html", ctx)


def export_ventas_csv(request):
    params = _get_params(request)
    rows = metrics.ultimas_ventas_filtradas(params, 10000)

    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="ventas_cejer_filtradas.csv"'
    response.write("\ufeff")

    writer = csv.writer(response)
    writer.writerow(["ID", "Fecha", "Hora", "Origen", "Destino", "Viaje", "Asiento", "Monto", "Agencia", "Usuario"])

    for r in rows:
        writer.writerow(r)

    return response


def export_ventas_excel(request):
    params = _get_params(request)
    rows = metrics.ultimas_ventas_filtradas(params, 10000)

    wb = Workbook()
    ws = wb.active
    ws.title = "Ventas"

    headers = ["ID", "Fecha", "Hora", "Origen", "Destino", "Viaje", "Asiento", "Monto", "Agencia", "Usuario"]
    ws.append(headers)

    for r in rows:
        ws.append(list(r))

    response = HttpResponse(content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    response["Content-Disposition"] = 'attachment; filename="ventas_cejer_filtradas.xlsx"'

    wb.save(response)
    return response



def _normalize_fila_for_template(f):
    """
    Recibe una fila dict (o similar) y devuelve un dict seguro para el template.
    Crea ticket_print usando el mejor identificador disponible.
    """
    if not isinstance(f, dict):
        # por si viene tuple o algo raro, lo dejamos como texto seguro
        return {"_raw": str(f), "ticket_print": ""}

    # Copia segura
    row = dict(f)

    # Normaliza texto básico
    fuente = (row.get("fuente") or row.get("Fuente") or "").strip() or "vendido"
    rol = (row.get("rol") or row.get("Rol") or "").strip() or "N/D"

    row["fuente"] = fuente
    row["rol"] = rol

    # --- Campo imprimible ---
    # 1) ticket directo (si existe)
    ticket = row.get("ticket") or row.get("Ticket")

    # 2) posibles IDs alternativos que suelen existir en tablas
    no_pago = row.get("no_pago") or row.get("NO_PAGO")
    num_transaccion = row.get("num_transaccion") or row.get("NUM_TRANSACCION")  # por si existe en algunas tablas
    cod_interno = row.get("cod_interno") or row.get("COD_INTERNO")
    cod_boleto = row.get("cod_boleto") or row.get("COD_BOLETO")
    id_ = row.get("id") or row.get("ID")

    # Lo que usaremos para seleccionar e imprimir
    row["ticket_print"] = (
        ticket
        or no_pago
        or num_transaccion
        or cod_interno
        or cod_boleto
        or id_
        or ""
    )

    return row

def validar_compra_rut(request):
    rut = (request.GET.get("rut") or "").strip()
    data = None

    if rut:
        data = ayuda_buscar_por_rut(rut) or {}

        # ✅ Normalizar filas para template (evita VariableDoesNotExist)
        filas = data.get("filas") or []
        filas_norm = []
        for f in filas:
            filas_norm.append(_normalize_fila_for_template(f))
        data["filas"] = filas_norm

        # Debug rápido (si quieres ver llaves reales)
        # if data.get("filas"):
        #     print("DEBUG keys fila0:", list(data["filas"][0].keys()))
        #     print("DEBUG ticket_print fila0:", data["filas"][0].get("ticket_print"))

    return render(request, "dashboard/validar_compra.html", {"rut": rut, "data": data})


@login_required
def crear_incidencia(request):
    if request.method == "POST":
        Incidencia.objects.create(
            rut=request.POST.get("rut", ""),
            rol=request.POST.get("rol", ""),
            resumen=request.POST.get("resumen", ""),
            observacion=request.POST.get("observacion", ""),
            correo=request.POST.get("correo", ""),
            telefono=request.POST.get("telefono", ""),
            creado_por=request.user,
        )
    return redirect(request.META.get("HTTP_REFERER", "/"))


@login_required
def validar_compra_pdf(request):
    rut = (request.GET.get("rut") or "").strip()
    data = ayuda_buscar_por_rut(rut) or {}

    if not data or not data.get("boletos"):
        return render_pdf_from_template(
            "pdf/pasaje_web.html",
            {
                "emision": timezone.now().strftime("%Y-%m-%d %H:%M"),
                "reserva": {"numero": "-"},
                "viaje": {
                    "fecha_salida": "-",
                    "hora_salida": "-",
                    "origen": "-",
                    "destino": "-",
                    "paradero": "-",
                },
                "boletos": [],
                "condiciones": "No existen registros para el RUT indicado.",
                "logo_base64": None,
            },
            filename="sin_registros.pdf",
        )

    context = {
        "emision": timezone.now().strftime("%Y-%m-%d %H:%M"),
        "reserva": data.get("reserva", {}),
        "viaje": data.get("viaje", {}),
        "boletos": data.get("boletos", []),
        "condiciones": data.get("condiciones_html", ""),
        "logo_base64": data.get("logo_base64"),
    }

    return render_pdf_from_template("pdf/pasaje_web.html", context, filename="pasaje_web.pdf")


@login_required
@require_POST
def imprimir_seleccionados(request):
    """
    Recibe lista de IDs imprimibles desde el template:
    - ticket (si existe)
    - o num_transaccion (fallback)
    """
    rut = (request.POST.get("rut") or "").strip()
    ids = request.POST.getlist("tickets")  # del checkbox name="tickets"

    if not ids:
        return render(
            request,
            "dashboard/imprimir_seleccionados.html",
            {"rut": rut, "tickets": [], "filas": [], "mensaje": "No seleccionaste pasajes para imprimir."},
        )

    from django.db import connections
    DB = "cejer"

    def fetchall(sql, params):
        with connections[DB].cursor() as cur:
            cur.execute(sql, params)
            return cur.fetchall()

    filas = []

    # ✅ Buscamos por ticket O por num_transaccion (porque en tu BI vienen muchos ticket=None)
    placeholders = ",".join(["%s"] * len(ids))

    # Intento principal: control_reserva
    try:
        sql = f"""
            SELECT
              'control_reserva' AS fuente,
              'PASAJERO' AS rol,
              cr.fecha_venta,
              cr.hora_venta,
              NULL AS rutcomprador,
              NULL AS nomcomprador,
              cr.rutcliente AS rutpasajero,
              cr.ori AS origen,
              cr.des AS destino,
              cr.fecha_salida,
              cr.hora_salida,
              cr.asiento,
              cr.cod_viaje,
              NULL AS formapago,
              NULL AS tipopago,
              cr.num_transaccion,
              cr.ticket,
              cr.no_pago
            FROM control_reserva cr
            WHERE (cr.ticket IN ({placeholders}) OR cr.num_transaccion IN ({placeholders}))
            ORDER BY cr.fecha_venta DESC, cr.hora_venta DESC
        """
        rows = fetchall(sql, ids + ids)

        for r in rows:
            fila = {
                "fuente": r[0],
                "rol": r[1],
                "fecha_venta": r[2],
                "hora_venta": r[3],
                "rutcomprador": r[4],
                "nomcomprador": r[5],
                "rutpasajero": r[6],
                "origen": r[7],
                "destino": r[8],
                "fecha_salida": r[9],
                "hora_salida": r[10],
                "asiento": r[11],
                "cod_viaje": r[12],
                "formapago": r[13],
                "tipopago": r[14],
                "num_transaccion": r[15],
                "ticket": r[16],
                "no_pago": r[17],
            }
            filas.append(_normalize_fila_for_template(fila))

    except Exception:
        pass

    return render(
        request,
        "dashboard/imprimir_seleccionados.html",
        {
            "rut": rut,
            "tickets": ids,
            "filas": filas,
            "mensaje": "" if filas else "No se pudo obtener detalle desde BD. Se listan los IDs seleccionados.",
        },
    )
