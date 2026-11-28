"""
PostgreSQL only: let the database itself refuse overlapping active reservations.

    EXCLUDE USING gist (resource_id WITH =, tstzrange(start_time, end_time) WITH &&)
    WHERE (status IN ('PENDING', 'APPROVED'))

On SQLite and MySQL this migration does nothing; protection there comes from the
CHECK constraint plus the locked ORM overlap query in app/services.py.
If the database user is not allowed to create the btree_gist extension, the
migration prints a notice and carries on instead of failing.
"""
import sys

from django.db import DatabaseError, migrations, transaction

CONSTRAINT = "no_overlapping_active_reservations"


def add_constraint(apps, schema_editor):
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    try:
        with transaction.atomic(using=connection.alias):
            with connection.cursor() as cursor:
                cursor.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")
                cursor.execute(
                    f"ALTER TABLE campus_reservation ADD CONSTRAINT {CONSTRAINT} "
                    "EXCLUDE USING gist (resource_id WITH =, tstzrange(start_time, end_time) WITH &&) "
                    "WHERE (status IN ('PENDING', 'APPROVED'))"
                )
    except DatabaseError as exc:
        sys.stderr.write(
            "\n  NOTICE: PostgreSQL exclusion constraint was not created "
            f"({str(exc).splitlines()[0]}).\n  The application-level overlap check still protects bookings.\n"
        )


def remove_constraint(apps, schema_editor):
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute(f"ALTER TABLE campus_reservation DROP CONSTRAINT IF EXISTS {CONSTRAINT}")


class Migration(migrations.Migration):
    dependencies = [("app", "0001_initial")]
    operations = [migrations.RunPython(add_constraint, remove_constraint)]
