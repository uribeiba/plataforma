from __future__ import annotations

from datetime import timedelta
from typing import Dict, Iterable, List, Optional, Tuple

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import connections, transaction
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST
from django.urls import reverse
from urllib.parse import urlencode


# ===========================
# DB aliases
# ===========================
DB_RO = "cejer"       # lectura
DB_RW = "cejer_rw"    # escritura


# ===========================
# Helpers navegación
# ===========================
def _get_filters(request):
    minutes = int(request.GET.get("minutes", request.POST.get("minutes", 15)))
    only_unpaid = (request.GET.get("only_unpaid", request.POST.get("only_unpaid", "0")) == "1")
    return minutes, only_unpaid


def _list_url(minutes: int, only_unpaid: bool):
    base = reverse("anticonejo_list")
    qs = urlencode({
        "minutes": minutes,
        "only_unpaid": "1" if only_unpaid else "0",
    })
    return f"{base}?{qs}"


def _redirect_back_to_list(request):
    minutes, only_unpaid = _get_filters(request)
    return redirect(_list_url(minutes, only_unpaid))


# ===========================
# Orden / lock helpers
# ===========================
def _order_status_for_session(sessionid: int):
    with connections[DB_RO].cursor() as cur:
        cur.execute(
            """
            SELECT row_id, order_approved, order_status
            FROM tb_users_orders
            WHERE order_webid = %s
            ORDER BY row_id DESC
            LIMIT 1
            """,
            [sessionid],
        )
        return cur.fetchone()


def _safe_release_lock(tomado_id: int, sessionid: int, mark_expired: bool = True):
    order = _order_status_for_session(sessionid)

    if order:
        _, order_approved, _ = order
        if order_approved == 1:
            return False, "PAGADO"

    with transaction.atomic(using=DB_RW):
        with connections[DB_RW].cursor() as cur:
            cur.execute("DELETE FROM asiento_tomado WHERE row_id = %s", [tomado_id])

            if mark_expired and order:
                order_row_id, order_approved, _ = order
                if order_approved != 1:
                    cur.execute(
                        """
                        UPDATE tb_users_orders
                        SET order_status='EXPIRED', order_isopen=0, order_update=NOW()
                        WHERE row_id = %s
                        """,
                        [order_row_id],
                    )

    return True, "OK"


# ===========================
# Hora salida helpers
# ===========================
def _parse_departure_dt(hhmm: str) -> Optional[timezone.datetime]:
    try:
        hh, mm = hhmm.split(":")
        hh_i, mm_i = int(hh), int(mm)
    except Exception:
        return None

    now = timezone.localtime()
    dep = now.replace(hour=hh_i, minute=mm_i, second=0, microsecond=0)

    # madrugada → mañana
    if (dep - now).total_seconds() < -12 * 3600:
        dep += timedelta(days=1)

    return dep


# ===========================
# Locks query
# ===========================
def _fetch_locks(minutes: int, only_unpaid: bool, limit: int = 200):
    now = timezone.now()
    cutoff = now - timedelta(minutes=minutes)
    window_start = now - timedelta(hours=48)

    sql = """
    SELECT
        t.row_id          AS tomado_id,
        t.sessionid       AS sessionid,
        t.cod_viaje       AS cod_viaje,
        t.asiento         AS asiento,
        t.fechahora       AS tomado_fechahora,
        t.ori             AS ori_code,
        NULLIF(t.hora,'') AS hora_salida,
        p.detalle         AS terminal_origen,
        o.row_id          AS order_row_id,
        o.order_status    AS order_status,
        o.order_approved  AS order_approved
    FROM asiento_tomado t
    LEFT JOIN (
        SELECT origen, MAX(detalle) AS detalle
        FROM paraderos
        GROUP BY origen
    ) p ON p.origen = t.ori
    LEFT JOIN tb_users_orders o ON o.order_webid = t.sessionid
    WHERE t.fechahora BETWEEN %s AND %s
    """
    params = [window_start, cutoff]

    if only_unpaid:
        sql += " AND (o.row_id IS NULL OR o.order_approved <> 1)"

    sql += " ORDER BY t.fechahora DESC LIMIT %s"
    params.append(limit)

    with connections[DB_RO].cursor() as cur:
        cur.execute(sql, params)
        cols = [c[0] for c in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]


# ===========================
# Views
# ===========================
@login_required
def anticonejo_list(request):
    minutes, only_unpaid = _get_filters(request)
    rows = _fetch_locks(minutes, only_unpaid, limit=300)

    return render(
        request,
        "dashboard/anticonejo_list.html",
        {"rows": rows, "minutes": minutes, "only_unpaid": only_unpaid},
    )


@require_POST
@login_required
def anticonejo_liberar(request, tomado_id: int):
    with connections[DB_RO].cursor() as cur:
        cur.execute(
            "SELECT row_id, sessionid, cod_viaje, asiento FROM asiento_tomado WHERE row_id=%s",
            [tomado_id],
        )
        r = cur.fetchone()

    if not r:
        messages.warning(request, "Ese bloqueo ya no existe.")
        return _redirect_back_to_list(request)

    row_id, sessionid, cod_viaje, asiento = r
    ok, reason = _safe_release_lock(row_id, sessionid)

    if ok:
        messages.success(request, f"✅ Liberado {cod_viaje} asiento {asiento}")
    else:
        messages.error(request, f"⛔ No liberado ({reason})")

    return _redirect_back_to_list(request)


@require_POST
@login_required
def anticonejo_liberar_sesion(request, sessionid: int):
    order = _order_status_for_session(sessionid)
    if order and order[1] == 1:
        messages.error(request, "Sesión pagada, no se libera.")
        return _redirect_back_to_list(request)

    with connections[DB_RO].cursor() as cur:
        cur.execute("SELECT row_id FROM asiento_tomado WHERE sessionid=%s", [sessionid])
        locks = [r[0] for r in cur.fetchall()]

    if not locks:
        messages.info(request, "No hay locks en esa sesión.")
        return _redirect_back_to_list(request)

    for lid in locks:
        _safe_release_lock(lid, sessionid)

    messages.success(request, f"Sesión {sessionid}: liberados {len(locks)} asientos.")
    return _redirect_back_to_list(request)


@require_POST
@login_required
def anticonejo_liberar_masivo(request):
    minutes, only_unpaid = _get_filters(request)
    rows = _fetch_locks(minutes, only_unpaid, limit=3000)

    released = skipped = 0
    for r in rows:
        ok, _ = _safe_release_lock(r["tomado_id"], r["sessionid"])
        released += int(ok)
        skipped += int(not ok)

    messages.success(
        request,
        f"🧹 Masivo: liberados={released}, saltados_pagados={skipped}",
    )
    return _redirect_back_to_list(request)


@require_POST
@login_required
def anticonejo_liberar_seleccionados(request):
    ids = [int(x) for x in request.POST.getlist("tomado_ids[]") if x.isdigit()]

    if not ids:
        messages.warning(request, "No seleccionaste bloqueos.")
        return _redirect_back_to_list(request)

    released = skipped = 0
    with connections[DB_RO].cursor() as cur:
        cur.execute(
            f"SELECT row_id, sessionid FROM asiento_tomado WHERE row_id IN ({','.join(['%s']*len(ids))})",
            ids,
        )
        for row_id, sessionid in cur.fetchall():
            ok, _ = _safe_release_lock(row_id, sessionid)
            released += int(ok)
            skipped += int(not ok)

    messages.success(request, f"Seleccionados: liberados={released}, saltados={skipped}")
    return _redirect_back_to_list(request)


@require_POST
@login_required
def anticonejo_liberar_criticos(request):
    try:
        depart_in = int(request.POST.get("depart_in", "15"))
    except ValueError:
        depart_in = 15

    rows = _fetch_locks(minutes=0, only_unpaid=True, limit=3000)
    now = timezone.localtime()

    released = skipped = 0
    for r in rows:
        hhmm = r.get("hora_salida")
        if not hhmm:
            continue
        dep = _parse_departure_dt(hhmm)
        if not dep:
            continue

        diff = (dep - now).total_seconds() / 60
        if 0 <= diff <= depart_in:
            ok, _ = _safe_release_lock(r["tomado_id"], r["sessionid"])
            released += int(ok)
            skipped += int(not ok)

    if released:
        messages.success(request, f"🚑 Críticos <{depart_in}m: liberados={released}, saltados={skipped}")
    else:
        messages.info(request, f"No hay críticos <{depart_in}m")

    return _redirect_back_to_list(request)
