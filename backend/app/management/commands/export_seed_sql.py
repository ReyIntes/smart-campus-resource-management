"""
Writes database_seed.sql: portable INSERT statements for the reference data
(departments, buildings, categories, resources) and the demo users.

    python manage.py export_seed_sql > ../database_seed.sql

Foreign keys use sub-selects on natural keys (code / name / username) instead of numeric
IDs, so the script runs on PostgreSQL, MySQL and SQLite and never breaks ID sequences.
Run it AFTER `python manage.py migrate`, on an empty database. Passwords are PBKDF2 hashes.
"""
from django.core.management.base import BaseCommand

from app.models import Building, Department, Resource, ResourceCategory, User


def lit(value):
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, (int, float)):
        return str(value)
    if hasattr(value, "strftime"):
        return "'" + value.strftime("%Y-%m-%d %H:%M:%S") + "'"
    text = str(value)
    assert "\\" not in text, "backslashes are not portable in SQL literals"
    return "'" + text.replace("'", "''") + "'"


def lookup(table, column, value):
    return f"(SELECT id FROM {table} WHERE {column} = {lit(value)})"


class Command(BaseCommand):
    help = "Print database_seed.sql to stdout."

    def handle(self, *args, **options):
        out = [
            "-- Smart Campus Resource & Facility Management System - sample data",
            "-- Run after `python manage.py migrate` on an EMPTY database.",
            "-- Demo accounts: see README.md (password for all: Campus@2026!). Hashes below are PBKDF2.",
            "",
        ]

        def insert(table, columns, values):
            out.append(f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({', '.join(values)});")

        out.append("-- Departments")
        for d in Department.objects.order_by("code"):
            insert("campus_department", ["name", "code"], [lit(d.name), lit(d.code)])
        out += ["", "-- Buildings"]
        for b in Building.objects.order_by("code"):
            insert("campus_building", ["name", "code"], [lit(b.name), lit(b.code)])
        out += ["", "-- Resource categories"]
        for c in ResourceCategory.objects.order_by("pk"):
            insert("campus_resource_category", ["name", "kind"], [lit(c.name), lit(c.kind)])
        out += ["", "-- Resources (rooms and equipment)"]
        for r in Resource.objects.select_related("category", "building").order_by("pk"):
            insert(
                "campus_resource",
                ["name", "category_id", "building_id", "location_detail", "capacity", "asset_tag", "description", "status", "created_at", "updated_at"],
                [lit(r.name), lookup("campus_resource_category", "name", r.category.name), lookup("campus_building", "code", r.building.code),
                 lit(r.location_detail), lit(r.capacity), lit(r.asset_tag), lit(r.description), lit(r.status),
                 "CURRENT_TIMESTAMP", "CURRENT_TIMESTAMP"],
            )
        out += ["", "-- Users (PBKDF2 password hashes)"]
        for u in User.objects.filter(is_superuser=False).order_by("pk"):
            insert(
                "campus_user",
                ["password", "last_login", "is_superuser", "username", "first_name", "last_name", "email", "is_staff",
                 "is_active", "date_joined", "role", "department_id", "id_number"],
                [lit(u.password), "NULL", "FALSE", lit(u.username), lit(u.first_name), lit(u.last_name), lit(u.email), "FALSE",
                 "TRUE", "CURRENT_TIMESTAMP", lit(u.role),
                 lookup("campus_department", "code", u.department.code) if u.department else "NULL", lit(u.id_number)],
            )
        self.stdout.write("\n".join(out) + "\n")
