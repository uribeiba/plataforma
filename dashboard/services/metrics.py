import hashlib
import json
from datetime import date
from django.db import connections
from django.core.cache import cache

DB = "cejer"
TABLE = "ventadiaria"

CACHE_TTL = 120  # 2 minutos (BI seguro, baja carga en RDS)


def cached(key: str, fn, ttl: int = CACHE_TTL):
    return cache.get_or_set(key, fn, ttl)


def _cache_key(prefix: str, params: dict | None = None, extra: dict | None = None) -> str:
    """
    Cache key estable y corta (hash). Evita problemas por orden aleatorio del dict.
    """
    payload = {
        "p": _normalize_params(params or {}),
        "e": extra or {},
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    h = hashlib.md5(raw.encode("utf-8")).hexdigest()
    return f"cejer:{prefix}:{h}"


def _clean_date(s: str) -> str:
    """
    Acepta YYYY-MM-DD, si no es válido devuelve "".
    """
    if not s:
        return ""
    s = str(s).strip()
    try:
        # valida formato ISO (YYYY-MM-DD)
        date.fromisoformat(s)
        return s
    except Exception:
        return ""


def _normalize_params(params: dict) -> dict:
    """
    Normaliza filtros soportados.
    - fechas inválidas -> ""
    - strings -> strip()
    """
    return {
        "from": _clean_date(params.get("from", "")),
        "to": _clean_date(params.get("to", "")),
        "agencia": str(params.get("agencia", "") or "").strip(),
        "ori": str(params.get("ori", "") or "").strip(),
        "des": str(params.get("des", "") or "").strip(),
    }


def _fetchone(sql, params=None):
    params = params or []
    with connections[DB].cursor() as cur:
        cur.execute(sql, params)
        row = cur.fetchone()
    return row[0] if row else 0


def _fetchall(sql, params=None):
    params = params or []
    with connections[DB].cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchall()


def _where_fecha(params: dict):
    """
    params: {"from": "YYYY-MM-DD", "to": "YYYY-MM-DD"}
    Si no vienen, default últimos 30 días.
    """
    p = _normalize_params(params)
    f = p.get("from")
    t = p.get("to")

    base = "fecha_venta <> '0000-00-00'"

    if f and t:
        return base + " AND fecha_venta BETWEEN %s AND %s", [f, t]
    if f and not t:
        return base + " AND fecha_venta >= %s", [f]
    if t and not f:
        return base + " AND fecha_venta <= %s", [t]

    return base + " AND fecha_venta >= DATE_SUB(CURDATE(), INTERVAL 30 DAY)", []


def _where_extra(params: dict):
    """
    params: {"agencia": "...", "ori": "...", "des": "..."}
    """
    p = _normalize_params(params)
    clauses = []
    values = []

    agencia = p.get("agencia")
    ori = p.get("ori")
    des = p.get("des")

    if agencia:
        clauses.append("agencia = %s")
        values.append(agencia)

    if ori:
        clauses.append("ori = %s")
        values.append(ori)

    if des:
        clauses.append("des = %s")
        values.append(des)

    if not clauses:
        return "", []

    return " AND " + " AND ".join(clauses), values


# =========================
# KPIs globales (los tuyos)
# =========================

def ventas_hoy():
    key = "kpi:ventas:hoy"

    def calc():
        sql = f"""
            SELECT COALESCE(SUM(valor),0)
            FROM {TABLE}
            WHERE fecha_venta = CURDATE()
              AND fecha_venta <> '0000-00-00'
        """
        return int(_fetchone(sql))

    return cached(key, calc)


def ventas_ultimos_7_dias():
    key = "kpi:ventas:7d"

    def calc():
        sql = f"""
            SELECT COALESCE(SUM(valor),0)
            FROM {TABLE}
            WHERE fecha_venta >= DATE_SUB(CURDATE(), INTERVAL 7 DAY)
              AND fecha_venta <> '0000-00-00'
        """
        return int(_fetchone(sql))

    return cached(key, calc)


def ventas_mes_actual():
    key = "kpi:ventas:mes_actual"

    def calc():
        sql = f"""
            SELECT COALESCE(SUM(valor),0)
            FROM {TABLE}
            WHERE YEAR(fecha_venta) = YEAR(CURDATE())
              AND MONTH(fecha_venta) = MONTH(CURDATE())
              AND fecha_venta <> '0000-00-00'
        """
        return int(_fetchone(sql))

    return cached(key, calc)


def series_ventas_30_dias():
    key = "chart:ventas:30d"

    def calc():
        sql = f"""
            SELECT fecha_venta, COALESCE(SUM(valor),0) total
            FROM {TABLE}
            WHERE fecha_venta >= DATE_SUB(CURDATE(), INTERVAL 30 DAY)
              AND fecha_venta <> '0000-00-00'
            GROUP BY fecha_venta
            ORDER BY fecha_venta ASC
        """
        rows = _fetchall(sql)
        return [{"date": str(d), "total": int(total)} for d, total in rows]

    return cached(key, calc)


def ultimas_ventas(limit=20):
    key = f"table:ultimas_ventas:{limit}"

    def calc():
        sql = f"""
            SELECT row_id, fecha_venta, hora_venta, ori, des, cod_viaje, asiento, valor, agencia, usuario
            FROM {TABLE}
            WHERE fecha_venta <> '0000-00-00'
            ORDER BY fecha_venta DESC, hora_venta DESC, row_id DESC
            LIMIT %s
        """
        return _fetchall(sql, [limit])

    return cached(key, calc)


def ventas_por_canal_30_dias():
    key = "kpi:canal:30d"

    def calc():
        sql = f"""
            SELECT
              CASE
                WHEN agencia IS NULL OR agencia = '' OR agencia = '0' THEN 'WEB'
                ELSE 'AGENCIA'
              END AS canal,
              COALESCE(SUM(valor),0) total,
              COUNT(*) cantidad
            FROM {TABLE}
            WHERE fecha_venta >= DATE_SUB(CURDATE(), INTERVAL 30 DAY)
              AND fecha_venta <> '0000-00-00'
            GROUP BY canal
            ORDER BY total DESC
        """
        rows = _fetchall(sql)
        return [{"canal": c, "total": int(t), "cantidad": int(q)} for c, t, q in rows]

    return cached(key, calc)


def top_rutas_30_dias(limit=10):
    key = f"top:rutas:30d:{limit}"

    def calc():
        sql = f"""
            SELECT ori, des, COUNT(*) cantidad, COALESCE(SUM(valor),0) total
            FROM {TABLE}
            WHERE fecha_venta >= DATE_SUB(CURDATE(), INTERVAL 30 DAY)
              AND fecha_venta <> '0000-00-00'
            GROUP BY ori, des
            ORDER BY total DESC
            LIMIT %s
        """
        rows = _fetchall(sql, [limit])
        return [{"ori": o, "des": d, "cantidad": int(c), "total": int(t)} for o, d, c, t in rows]

    return cached(key, calc)


def top_agencias_30_dias(limit=10):
    key = f"top:agencias:30d:{limit}"

    def calc():
        sql = f"""
            SELECT agencia, COUNT(*) cantidad, COALESCE(SUM(valor),0) total
            FROM {TABLE}
            WHERE fecha_venta >= DATE_SUB(CURDATE(), INTERVAL 30 DAY)
              AND fecha_venta <> '0000-00-00'
              AND agencia IS NOT NULL AND agencia <> '' AND agencia <> '0'
            GROUP BY agencia
            ORDER BY total DESC
            LIMIT %s
        """
        rows = _fetchall(sql, [limit])
        return [{"agencia": a, "cantidad": int(c), "total": int(t)} for a, c, t in rows]

    return cached(key, calc)


def top_usuarios_30_dias(limit=10):
    key = f"top:usuarios:30d:{limit}"

    def calc():
        sql = f"""
            SELECT usuario, COUNT(*) cantidad, COALESCE(SUM(valor),0) total
            FROM {TABLE}
            WHERE fecha_venta >= DATE_SUB(CURDATE(), INTERVAL 30 DAY)
              AND fecha_venta <> '0000-00-00'
              AND usuario IS NOT NULL AND usuario <> '' AND usuario <> '0'
            GROUP BY usuario
            ORDER BY total DESC
            LIMIT %s
        """
        rows = _fetchall(sql, [limit])
        return [{"usuario": u, "cantidad": int(c), "total": int(t)} for u, c, t in rows]

    return cached(key, calc)


def clientes_unicos_30_dias():
    key = "kpi:clientes:unicos:30d"

    def calc():
        sql = f"""
            SELECT COUNT(DISTINCT COD_INTERNO)
            FROM {TABLE}
            WHERE fecha_venta >= DATE_SUB(CURDATE(), INTERVAL 30 DAY)
              AND fecha_venta <> '0000-00-00'
              AND COD_INTERNO IS NOT NULL
              AND COD_INTERNO <> 0
        """
        return int(_fetchone(sql))

    return cached(key, calc)


def clientes_con_recompra_30_dias():
    key = "kpi:clientes:recompra:30d"

    def calc():
        sql = f"""
            SELECT COUNT(*) FROM (
                SELECT COD_INTERNO
                FROM {TABLE}
                WHERE fecha_venta >= DATE_SUB(CURDATE(), INTERVAL 30 DAY)
                  AND fecha_venta <> '0000-00-00'
                  AND COD_INTERNO IS NOT NULL
                  AND COD_INTERNO <> 0
                GROUP BY COD_INTERNO
                HAVING COUNT(*) >= 2
            ) t
        """
        return int(_fetchone(sql))

    return cached(key, calc)


def tasa_recompra_30_dias():
    key = "kpi:clientes:tasa_recompra:30d"

    def calc():
        total = clientes_unicos_30_dias()
        if total == 0:
            return 0
        recompra = clientes_con_recompra_30_dias()
        return round((recompra / total) * 100, 1)

    return cached(key, calc)


def top_clientes_30_dias(limit=10):
    key = f"top:clientes:30d:{limit}"

    def calc():
        sql = f"""
            SELECT COD_INTERNO, COUNT(*) cantidad, COALESCE(SUM(valor),0) total
            FROM {TABLE}
            WHERE fecha_venta >= DATE_SUB(CURDATE(), INTERVAL 30 DAY)
              AND fecha_venta <> '0000-00-00'
              AND COD_INTERNO IS NOT NULL
              AND COD_INTERNO <> 0
            GROUP BY COD_INTERNO
            ORDER BY cantidad DESC
            LIMIT %s
        """
        rows = _fetchall(sql, [limit])
        return [{"cliente": c, "cantidad": int(q), "total": int(t)} for c, q, t in rows]

    return cached(key, calc)


# =========================
# Modo filtrado (Fase 2)
# =========================

def kpis_filtrados(params: dict):
    key = _cache_key("kpi:filtrado", params)

    def calc():
        where_fecha, p1 = _where_fecha(params)
        where_extra, p2 = _where_extra(params)

        sql = f"""
            SELECT
              COUNT(*) total_registros,
              COUNT(DISTINCT COD_INTERNO) clientes_unicos,
              COUNT(DISTINCT COD_BOLETO) boletos_unicos,
              COALESCE(SUM(valor),0) total_monto
            FROM {TABLE}
            WHERE {where_fecha}
            {where_extra}
        """
        with connections[DB].cursor() as cur:
            cur.execute(sql, p1 + p2)
            row = cur.fetchone() or (0, 0, 0, 0)

        total_registros, clientes_unicos, boletos_unicos, total_monto = row
        return {
            "total_registros": int(total_registros or 0),
            "clientes_unicos": int(clientes_unicos or 0),
            "boletos_unicos": int(boletos_unicos or 0),
            "total_monto": int(total_monto or 0),
        }

    return cached(key, calc)


def series_ventas(params: dict):
    key = _cache_key("chart:ventas", params)

    def calc():
        where_fecha, p1 = _where_fecha(params)
        where_extra, p2 = _where_extra(params)

        sql = f"""
            SELECT fecha_venta, COALESCE(SUM(valor),0) total
            FROM {TABLE}
            WHERE {where_fecha}
            {where_extra}
            GROUP BY fecha_venta
            ORDER BY fecha_venta ASC
        """
        rows = _fetchall(sql, p1 + p2)
        return [{"date": str(d), "total": int(total)} for d, total in rows]

    return cached(key, calc)


def ultimas_ventas_filtradas(params: dict, limit=50):
    key = _cache_key("table:ultimas", params, extra={"limit": int(limit)})

    def calc():
        where_fecha, p1 = _where_fecha(params)
        where_extra, p2 = _where_extra(params)

        sql = f"""
            SELECT row_id, fecha_venta, hora_venta, ori, des, cod_viaje, asiento, valor, agencia, usuario
            FROM {TABLE}
            WHERE {where_fecha}
            {where_extra}
            ORDER BY fecha_venta DESC, hora_venta DESC, row_id DESC
            LIMIT %s
        """
        return _fetchall(sql, p1 + p2 + [limit])

    return cached(key, calc)


def top_rutas(params: dict, limit=10):
    key = _cache_key("top:rutas", params, extra={"limit": int(limit)})

    def calc():
        where_fecha, p1 = _where_fecha(params)
        where_extra, p2 = _where_extra(params)

        sql = f"""
            SELECT ori, des, COUNT(*) cantidad, COALESCE(SUM(valor),0) total
            FROM {TABLE}
            WHERE {where_fecha}
            {where_extra}
            GROUP BY ori, des
            ORDER BY total DESC
            LIMIT %s
        """
        rows = _fetchall(sql, p1 + p2 + [limit])
        return [{"ori": o, "des": d, "cantidad": int(c), "total": int(t)} for o, d, c, t in rows]

    return cached(key, calc)


def top_agencias(params: dict, limit=10):
    key = _cache_key("top:agencias", params, extra={"limit": int(limit)})

    def calc():
        where_fecha, p1 = _where_fecha(params)
        sql = f"""
            SELECT agencia, COUNT(*) cantidad, COALESCE(SUM(valor),0) total
            FROM {TABLE}
            WHERE {where_fecha}
              AND agencia IS NOT NULL AND agencia <> '' AND agencia <> '0'
            GROUP BY agencia
            ORDER BY total DESC
            LIMIT %s
        """
        rows = _fetchall(sql, p1 + [limit])
        return [{"agencia": a, "cantidad": int(c), "total": int(t)} for a, c, t in rows]

    return cached(key, calc)


def top_usuarios(params: dict, limit=10):
    key = _cache_key("top:usuarios", params, extra={"limit": int(limit)})

    def calc():
        where_fecha, p1 = _where_fecha(params)
        where_extra, p2 = _where_extra(params)

        sql = f"""
            SELECT usuario, COUNT(*) cantidad, COALESCE(SUM(valor),0) total
            FROM {TABLE}
            WHERE {where_fecha}
            {where_extra}
              AND usuario IS NOT NULL AND usuario <> '' AND usuario <> '0'
            GROUP BY usuario
            ORDER BY total DESC
            LIMIT %s
        """
        rows = _fetchall(sql, p1 + p2 + [limit])
        return [{"usuario": u, "cantidad": int(c), "total": int(t)} for u, c, t in rows]

    return cached(key, calc)

def ventas_por_canal(params: dict):
    """
    Ventas por canal (WEB / AGENCIA) respetando filtros:
    from / to / agencia / ori / des
    """
    key = _cache_key("kpi:canal:filtrado", params)

    def calc():
        where_fecha, p1 = _where_fecha(params)
        where_extra, p2 = _where_extra(params)

        sql = f"""
            SELECT
              CASE
                WHEN agencia IS NULL OR agencia = '' OR agencia = '0'
                  THEN 'WEB'
                ELSE 'AGENCIA'
              END AS canal,
              COUNT(*) cantidad,
              COALESCE(SUM(valor),0) total
            FROM {TABLE}
            WHERE {where_fecha}
            {where_extra}
            GROUP BY canal
            ORDER BY total DESC
        """
        rows = _fetchall(sql, p1 + p2)
        return [
            {
                "canal": canal,
                "cantidad": int(cantidad),
                "total": int(total),
            }
            for canal, cantidad, total in rows
        ]

    return cached(key, calc)


def db_status():
    """
    Estado liviano (solo lectura) con tolerancia a fallos:
    - DB, VERSION, NOW siempre que se pueda
    - Threads_connected/Threads_running por performance_schema (SELECT) o fallback SHOW STATUS
    - Nivel: ok / warn / crit
    """
    def _run():
        info = {
            "ok": False,
            "level": "crit",   # ok | warn | crit
            "db": "",
            "mysql": "",
            "now": "",
            "threads_connected": None,
            "threads_running": None,
            "error": "",
        }

        # 1) Datos básicos (no deberían fallar)
        try:
            info["db"] = str(_fetchone("SELECT DATABASE()") or "")
        except Exception as e:
            info["error"] += f"DB:{e} | "

        try:
            info["mysql"] = str(_fetchone("SELECT VERSION()") or "")
        except Exception as e:
            info["error"] += f"VERSION:{e} | "

        try:
            info["now"] = str(_fetchone("SELECT DATE_FORMAT(NOW(), '%Y-%m-%d %H:%i:%s')") or "")
        except Exception as e:
            info["error"] += f"NOW:{e} | "

        # 2) Conexiones: intento 1 (performance_schema, es SELECT)
        def _ps_status(var_name: str):
            sql = """
                SELECT VARIABLE_VALUE
                FROM performance_schema.global_status
                WHERE VARIABLE_NAME = %s
            """
            with connections[DB].cursor() as cur:
                cur.execute(sql, [var_name])
                row = cur.fetchone()
                return int(row[0]) if row and row[0] is not None else None

        # 3) Conexiones: intento 2 (SHOW STATUS fallback)
        def _show_status(var_name: str):
            with connections[DB].cursor() as cur:
                cur.execute("SHOW STATUS LIKE %s", [var_name])
                row = cur.fetchone()
                # row = (Variable_name, Value)
                return int(row[1]) if row and len(row) >= 2 and row[1] is not None else None

        try:
            tc = _ps_status("Threads_connected")
            tr = _ps_status("Threads_running")
            info["threads_connected"] = tc
            info["threads_running"] = tr
        except Exception as e1:
            # fallback
            try:
                info["threads_connected"] = _show_status("Threads_connected")
                info["threads_running"] = _show_status("Threads_running")
            except Exception as e2:
                info["error"] += f"THREADS:{e1} / {e2} | "

        # 4) Determinar OK real
        # Si tenemos db + mysql, al menos el monitor está conectado
        if info["db"] and info["mysql"]:
            info["ok"] = True

        # 5) Umbrales (ajústalos a tu realidad)
        # Si no pudimos leer conexiones, no castigamos: queda OK si conecta.
        tc = info["threads_connected"]
        tr = info["threads_running"]

        if not info["ok"]:
            info["level"] = "crit"
        else:
            # Umbrales sugeridos (conservadores)
            # - warn si > 60 conexiones o > 20 running
            # - crit si > 120 conexiones o > 40 running
            if (tc is not None and tc >= 120) or (tr is not None and tr >= 40):
                info["level"] = "crit"
            elif (tc is not None and tc >= 60) or (tr is not None and tr >= 20):
                info["level"] = "warn"
            else:
                info["level"] = "ok"

        return info

    return cached("db_status:v2", _run, ttl=20)  # 20s = reactivo, pero seguro


# ==========================================================
# MESA DE AYUDA: Validar compra por RUT (solo lectura)
# Fuente real: vendido / boletosvendidos / control_reserva
# ==========================================================

import re


def _normalize_rut(rut: str) -> str:
    """
    Normaliza RUT: sin puntos, con guion si viene DV.
    Acepta: 19.889.214-9 / 19889214-9 / 198892149
    Devuelve: 19889214-9 (preferido) o string limpio.
    """
    if not rut:
        return ""
    s = str(rut).strip().lower().replace(".", "").replace(" ", "")

    if "-" in s:
        return s

    # si viene sin guion: ultimo char DV (0-9 o k)
    if re.fullmatch(r"\d{7,8}[0-9k]", s):
        return f"{s[:-1]}-{s[-1]}"

    return s


def _rut_variants(rut: str):
    """
    (rut_con_guion, rut_sin_guion) para cubrir BD que guarda distinto
    """
    r = _normalize_rut(rut)
    return r, r.replace("-", "")


def _dictfetchall(sql: str, params=None):
    params = params or []
    with connections[DB].cursor() as cur:
        cur.execute(sql, params)
        cols = [c[0] for c in cur.description]
        return [dict(zip(cols, row)) for row in cur.fetchall()]


def ayuda_resumen_por_rut(rut_input: str):
    """
    Devuelve contadores tipo:
    - total_comprador
    - total_pasajero
    - total_registros
    """
    rut, rut2 = _rut_variants(rut_input)
    key = _cache_key("helpdesk:resumen_rut", {"rut": rut}, extra={"rut2": rut2})

    def calc():
        sql = """
        SELECT
          %s AS rut_buscado,

          (SELECT COUNT(*) FROM boletosvendidos WHERE rutcomprador IN (%s, %s)) +
          (SELECT COUNT(*) FROM vendido        WHERE rutcomprador IN (%s, %s)) +
          (SELECT COUNT(*) FROM control_reserva WHERE rutcliente IN (%s, %s))
          AS total_comprador,

          (SELECT COUNT(*) FROM boletosvendidos WHERE rutpasajero IN (%s, %s)) +
          (SELECT COUNT(*) FROM vendido        WHERE rutpasajero IN (%s, %s))
          AS total_pasajero,

          (SELECT COUNT(*) FROM boletosvendidos WHERE rutcomprador IN (%s, %s) OR rutpasajero IN (%s, %s)) +
          (SELECT COUNT(*) FROM vendido        WHERE rutcomprador IN (%s, %s) OR rutpasajero IN (%s, %s)) +
          (SELECT COUNT(*) FROM control_reserva WHERE rutcliente IN (%s, %s))
          AS total_registros
        """
        p = [
            rut,
            rut, rut2,
            rut, rut2,
            rut, rut2,
            rut, rut2,
            rut, rut2,
            rut, rut2, rut, rut2,
            rut, rut2, rut, rut2,
            rut, rut2,
        ]

        rows = _dictfetchall(sql, p)
        return rows[0] if rows else {
            "rut_buscado": rut,
            "total_comprador": 0,
            "total_pasajero": 0,
            "total_registros": 0,
        }

    return cached(key, calc, ttl=60)


def ayuda_detalle_por_rut(rut_input: str, limit: int = 200):
    """
    Trae detalle unificado (vendido / boletosvendidos / control_reserva).
    Limit alto por si el cliente tiene historial, pero puedes bajarlo.
    """
    rut, rut2 = _rut_variants(rut_input)
    key = _cache_key("helpdesk:detalle_rut", {"rut": rut}, extra={"rut2": rut2, "limit": int(limit)})

    def calc():
        # OJO: usamos placeholders %s (estilo django/mysqlclient)
        sql = f"""
        (
          SELECT
            'boletosvendidos' AS fuente,
            CASE
              WHEN b.rutcomprador IN (%s, %s) THEN 'COMPRADOR'
              WHEN b.rutpasajero  IN (%s, %s) THEN 'PASAJERO'
              ELSE 'OTRO'
            END AS rol,
            b.fecha_venta,
            b.hora_venta,
            b.rutcomprador,
            b.nomcomprador,
            b.rutpasajero,
            b.origen,
            b.destino,
            b.fecha_salida,
            b.hora_salida,
            b.asiento,
            b.cod_viaje,
            b.formapago,
            b.tipopago,
            NULL AS num_transaccion,
            NULL AS ticket,
            NULL AS no_pago
          FROM boletosvendidos b
          WHERE b.rutcomprador IN (%s, %s) OR b.rutpasajero IN (%s, %s)
        )

        UNION ALL

        (
          SELECT
            'vendido' AS fuente,
            CASE
              WHEN v.rutcomprador IN (%s, %s) THEN 'COMPRADOR'
              WHEN v.rutpasajero  IN (%s, %s) THEN 'PASAJERO'
              ELSE 'OTRO'
            END AS rol,
            v.fecha_venta,
            v.hora_venta,
            v.rutcomprador,
            v.nomcomprador,
            v.rutpasajero,
            v.origen,
            v.destino,
            v.fecha_salida,
            v.hora_salida,
            v.asiento,
            v.cod_viaje,
            v.formapago,
            v.tipopago,
            NULL AS num_transaccion,
            NULL AS ticket,
            NULL AS no_pago
          FROM vendido v
          WHERE v.rutcomprador IN (%s, %s) OR v.rutpasajero IN (%s, %s)
        )

        UNION ALL

        (
          SELECT
            'control_reserva' AS fuente,
            'COMPRADOR' AS rol,
            cr.fecha_venta,
            cr.hora_venta,
            cr.rutcliente AS rutcomprador,
            cr.nomcliente AS nomcomprador,
            NULL AS rutpasajero,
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
          WHERE cr.rutcliente IN (%s, %s)
        )

        ORDER BY fecha_venta DESC, hora_venta DESC
        LIMIT %s
        """

        p = [
            # boletosvendidos CASE
            rut, rut2, rut, rut2,
            # boletosvendidos WHERE
            rut, rut2, rut, rut2,

            # vendido CASE
            rut, rut2, rut, rut2,
            # vendido WHERE
            rut, rut2, rut, rut2,

            # control_reserva WHERE
            rut, rut2,

            int(limit),
        ]

        return _dictfetchall(sql, p)

    return cached(key, calc, ttl=60)


def ayuda_buscar_por_rut(rut_input: str, limit: int = 200):
    """
    Función “todo en uno” para la vista:
    - rut_normalizado
    - resumen
    - rol_global
    - filas
    """
    rut_norm = _normalize_rut(rut_input)
    rut, rut2 = _rut_variants(rut_input)

    resumen = ayuda_resumen_por_rut(rut_input)
    filas = ayuda_detalle_por_rut(rut_input, limit=limit)

    roles = {f.get("rol") for f in filas if f.get("rol")}
    if "COMPRADOR" in roles and "PASAJERO" in roles:
        rol_global = "AMBOS"
    elif "COMPRADOR" in roles:
        rol_global = "COMPRADOR"
    elif "PASAJERO" in roles:
        rol_global = "PASAJERO"
    else:
        rol_global = "SIN_DATOS"

    return {
        "rut_normalizado": rut_norm,
        "rut_sin_guion": rut2,
        "resumen": resumen,
        "rol_global": rol_global,
        "filas": filas,
    }
