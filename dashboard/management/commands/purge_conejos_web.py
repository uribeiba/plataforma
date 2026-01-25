from django.core.management.base import BaseCommand
from django.db import connections, transaction
from django.utils import timezone

class Command(BaseCommand):
    help = "Libera asientos web bloqueados sin pago (anticonejo)."

    def add_arguments(self, parser):
        parser.add_argument("--minutes", type=int, default=20, help="Minutos para considerar vencido (default 20)")
        parser.add_argument("--dry-run", action="store_true", help="Solo muestra qué liberaría, sin ejecutar")
        parser.add_argument("--limit", type=int, default=500, help="Máximo de registros a liberar por corrida")

    def handle(self, *args, **opts):
        minutes = opts["minutes"]
        dry_run = opts["dry_run"]
        limit = opts["limit"]

        # 1) Obtener candidatos (lectura con cejer readonly)
        q_select = f"""
            SELECT
                t.row_id, t.sessionid, t.cod_viaje, t.asiento, t.fechahora,
                o.row_id AS order_row_id, o.order_approved, o.order_status
            FROM asiento_tomado t
            LEFT JOIN tb_users_orders o ON o.order_webid = t.sessionid
            WHERE t.fechahora < (NOW() - INTERVAL %s MINUTE)
              AND (o.row_id IS NULL OR o.order_approved IS NULL OR o.order_approved <> 1)
            ORDER BY t.fechahora ASC
            LIMIT %s;
        """

        with connections["cejer"].cursor() as c:
            c.execute(q_select, [minutes, limit])
            rows = c.fetchall()

        if not rows:
            self.stdout.write(self.style.SUCCESS("OK: no hay bloqueos web vencidos para liberar."))
            return

        self.stdout.write(f"Encontrados {len(rows)} bloqueos web vencidos (>{minutes} min).")

        # Mostrar resumen
        for r in rows[:20]:
            row_id, sessionid, cod_viaje, asiento, fechahora, order_row_id, order_approved, order_status = r
            self.stdout.write(f"- t.row_id={row_id} webid={sessionid} viaje={cod_viaje} asiento={asiento} "
                              f"t={fechahora} order_row_id={order_row_id} approved={order_approved} status={order_status}")

        if dry_run:
            self.stdout.write(self.style.WARNING("DRY-RUN: no se ejecutó ningún DELETE/UPDATE."))
            return

        # 2) Ejecutar liberación (escritura con cejer_rw)
        t_ids = [r[0] for r in rows if r[0] is not None]
        order_ids = [r[5] for r in rows if r[5] is not None]  # order_row_id

        q_delete = "DELETE FROM asiento_tomado WHERE row_id IN (%s)" % ",".join(["%s"] * len(t_ids))

        # OJO: no tocamos órdenes pagadas, solo las no aprobadas.
        q_update_orders = "UPDATE tb_users_orders SET order_status='EXPIRED', order_isopen=0, order_update=NOW() " \
                          "WHERE row_id IN (%s) AND (order_approved IS NULL OR order_approved <> 1)" % ",".join(["%s"] * len(order_ids)) \
                          if order_ids else None

        with transaction.atomic(using="cejer_rw"):
            with connections["cejer_rw"].cursor() as cw:
                if order_ids and q_update_orders:
                    cw.execute(q_update_orders, order_ids)

                cw.execute(q_delete, t_ids)

        self.stdout.write(self.style.SUCCESS(f"OK: liberados {len(t_ids)} asientos web."))
        if order_ids:
            self.stdout.write(self.style.SUCCESS(f"OK: marcadas {len(order_ids)} órdenes como EXPIRED (si aplicaba)."))
