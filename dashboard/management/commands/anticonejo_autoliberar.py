from __future__ import annotations

from django.core.management.base import BaseCommand
from django.conf import settings
from django.db import connections, transaction
from django.utils import timezone

from datetime import timedelta

DB_RO = "cejer"
DB_RW = "cejer_rw"


def _order_status_for_session(sessionid: int):
    with connections[DB_RO].cursor() as cur:
        cur.execute("""
            SELECT row_id, order_approved, order_status
            FROM tb_users_orders
            WHERE order_webid = %s
            ORDER BY row_id DESC
            LIMIT 1
        """, [sessionid])
        return cur.fetchone()


def _safe_release_lock(tomado_id: int, sessionid: int, mark_expired: bool = True):
    order = _order_status_for_session(sessionid)
    if order:
        _, approved, _ = order
        if approved == 1:
            return (False, "PAGADO")

    with transaction.atomic(using=DB_RW):
        with connections[DB_RW].cursor() as cur:
            cur.execute("DELETE FROM asiento_tomado WHERE row_id=%s", [tomado_id])

            if mark_expired and order:
                order_row_id, approved, _ = order
                if approved != 1:
                    cur.execute("""
                        UPDATE tb_users_orders
                        SET order_status='EXPIRED', order_isopen=0, order_update=NOW()
                        WHERE row_id=%s
                    """, [order_row_id])
    return (True, "OK")


def _fetch_locks(minutes: int, only_unpaid: bool, limit: int):
    now = timezone.now()
    cutoff = now - timedelta(minutes=minutes)
    window_start = now - timedelta(hours=48)

    sql = """
    SELECT
        t.row_id AS tomado_id,
        t.sessionid AS sessionid
    FROM asiento_tomado t
    LEFT JOIN tb_users_orders o ON o.order_webid = t.sessionid
    WHERE t.fechahora >= %s
      AND t.fechahora <= %s
    """
    params = [window_start, cutoff]

    if only_unpaid:
        sql += " AND (o.row_id IS NULL OR o.order_approved <> 1)"

    sql += " ORDER BY t.fechahora ASC LIMIT %s"
    params.append(limit)

    with connections[DB_RO].cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchall()  # [(tomado_id, sessionid), ...]


class Command(BaseCommand):
    help = "Autolibera locks vencidos (anticonejo) sin tocar pagados."

    def add_arguments(self, parser):
        parser.add_argument("--minutes", type=int, default=15)
        parser.add_argument("--only-unpaid", action="store_true", default=True)
        parser.add_argument("--limit", type=int, default=3000)

    def handle(self, *args, **opts):
        minutes = opts["minutes"]
        only_unpaid = opts["only_unpaid"]
        limit = opts["limit"]

        locks = _fetch_locks(minutes=minutes, only_unpaid=only_unpaid, limit=limit)

        released = 0
        skipped_paid = 0

        for tomado_id, sessionid in locks:
            ok, _ = _safe_release_lock(int(tomado_id), int(sessionid), mark_expired=True)
            if ok:
                released += 1
            else:
                skipped_paid += 1

        self.stdout.write(self.style.SUCCESS(
            f"OK autoliberar: released={released} skipped_paid={skipped_paid} minutes={minutes}"
        ))
