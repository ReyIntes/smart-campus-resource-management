"""
Fills the database with realistic sample data for demos and the oral defense.

    python manage.py seed_demo            # safe to run more than once
    python manage.py seed_demo --reset    # wipe reservations/logs/maintenance and rebuild them

All demo accounts share one password (printed at the end, and listed in README.md).
"""
import random
from datetime import datetime, time, timedelta

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from app.models import (
    AuditLog, Building, Department, EquipmentConditionLog, MaintenanceRequest,
    Reservation, Resource, ResourceCategory, User,
)

DEMO_PASSWORD = "Campus@2026!"

DEPARTMENTS = [("CCS", "College of Computing Studies"), ("COE", "College of Engineering"),
               ("CAS", "College of Arts and Sciences"), ("CBA", "College of Business Administration")]
BUILDINGS = [("SCI", "Science Hall"), ("ENG", "Engineering Building"), ("LIB", "Library and Learning Commons"), ("STC", "Student Center")]
CATEGORIES = [
    ("Lecture Room", "ROOM"), ("Computer Laboratory", "ROOM"), ("Conference Room", "ROOM"), ("Science Laboratory", "ROOM"),
    ("Audio-Visual Equipment", "EQUIPMENT"), ("Laboratory Equipment", "EQUIPMENT"), ("Computing Equipment", "EQUIPMENT"),
]
# name, category, building, location, capacity, asset_tag, description
RESOURCES = [
    ("Lecture Room 101", "Lecture Room", "SCI", "Room 101", 60, None, "Tiered seating, ceiling projector and wireless microphone."),
    ("Lecture Room 204", "Lecture Room", "SCI", "Room 204", 45, None, "Flat-floor classroom with movable chairs and a whiteboard wall."),
    ("Computer Lab A", "Computer Laboratory", "ENG", "Room 305", 40, None, "40 workstations, dual monitors, Linux and Windows images."),
    ("Computer Lab B", "Computer Laboratory", "ENG", "Room 306", 30, None, "30 workstations configured for networking and cybersecurity labs."),
    ("Innovation Conference Room", "Conference Room", "LIB", "2nd floor", 14, None, "Round table, wall display and video-conference camera."),
    ("Study Pod 3", "Conference Room", "LIB", "Ground floor", 6, None, "Quiet pod with whiteboard and a screen for group study."),
    ("Chemistry Laboratory", "Science Laboratory", "SCI", "Room 110", 24, None, "Fume hoods, eight benches, eyewash station. Faculty-supervised sessions."),
    ("Student Center Hall", "Conference Room", "STC", "Main hall", 120, None, "Open hall with a stage, used for orientations and seminars."),
    ("Portable Projector P-01", "Audio-Visual Equipment", "LIB", "Equipment desk", 1, "AV-PRJ-001", "4000-lumen HDMI projector with carry case."),
    ("Portable Projector P-02", "Audio-Visual Equipment", "LIB", "Equipment desk", 1, "AV-PRJ-002", "4000-lumen HDMI projector with carry case."),
    ("Wireless PA System", "Audio-Visual Equipment", "STC", "Equipment desk", 1, "AV-PA-001", "Two wireless microphones, speaker and mixer."),
    ("Digital Oscilloscope", "Laboratory Equipment", "ENG", "Lab store", 1, "LAB-OSC-001", "100 MHz four-channel oscilloscope."),
    ("Microscope Set (10 units)", "Laboratory Equipment", "SCI", "Lab store", 1, "LAB-MIC-010", "Ten compound microscopes with slides and lens kit."),
    ("Laptop Cart (20 laptops)", "Computing Equipment", "ENG", "Lab store", 1, "CMP-LAP-020", "Charging cart with 20 student laptops."),
    ("3D Printer Prusa MK4", "Computing Equipment", "ENG", "Makerspace", 1, "CMP-3DP-001", "Desktop 3D printer, PLA filament included."),
    ("Old Lecture Room 12", "Lecture Room", "SCI", "Room 012", 30, None, "Closed for renovation."),
]
USERS = [
    # username, first, last, email, role, dept, id_number
    ("facility.admin", "Maria", "Santos", "maria.santos@campus.example", "FACILITY_ADMIN", "COE", "EMP-0001"),
    ("custodian1", "Jose", "Ramos", "jose.ramos@campus.example", "CUSTODIAN", None, "EMP-0002"),
    ("faculty1", "Elena", "Cruz", "elena.cruz@campus.example", "FACULTY", "CCS", "EMP-0101"),
    ("faculty2", "Paolo", "Reyes", "paolo.reyes@campus.example", "FACULTY", "CAS", "EMP-0102"),
    ("student1", "Ana", "Dizon", "ana.dizon@campus.example", "STUDENT", "CCS", "2022-0001"),
    ("student2", "Marco", "Villanueva", "marco.villanueva@campus.example", "STUDENT", "COE", "2022-0002"),
    ("student3", "Liza", "Mendoza", "liza.mendoza@campus.example", "STUDENT", "CBA", "2023-0003"),
]
BLOCKS = [(8, 10), (10, 12), (13, 15), (15, 17), (18, 20)]
PURPOSES = ["Group study session", "Thesis consultation", "Class activity", "Org planning meeting", "Practical exam practice",
            "Club workshop", "Research presentation rehearsal", "Make-up class", "Seminar preparation", "Project demo"]


def local(day, hour):
    return timezone.make_aware(datetime.combine(day, time(hour)))


class Command(BaseCommand):
    help = "Create demo departments, buildings, resources, users and reservations."

    def add_arguments(self, parser):
        parser.add_argument("--reset", action="store_true", help="delete reservations, logs and maintenance first")
        parser.add_argument("--password", default=DEMO_PASSWORD, help="password for all demo accounts")

    @transaction.atomic
    def handle(self, *args, **options):
        if options["reset"]:
            EquipmentConditionLog.objects.all().delete()
            MaintenanceRequest.objects.all().delete()
            Reservation.objects.all().delete()
            AuditLog.objects.all().delete()

        depts = {code: Department.objects.get_or_create(code=code, defaults={"name": name})[0] for code, name in DEPARTMENTS}
        buildings = {code: Building.objects.get_or_create(code=code, defaults={"name": name})[0] for code, name in BUILDINGS}
        cats = {name: ResourceCategory.objects.get_or_create(name=name, defaults={"kind": kind})[0] for name, kind in CATEGORIES}

        resources = {}
        for name, cat, bcode, loc, cap, tag, desc in RESOURCES:
            res, _ = Resource.objects.get_or_create(
                name=name, building=buildings[bcode],
                defaults={"category": cats[cat], "location_detail": loc, "capacity": cap, "asset_tag": tag, "description": desc},
            )
            resources[name] = res
        Resource.objects.filter(name="Old Lecture Room 12").update(status=Resource.Status.RETIRED)

        users = {}
        for username, first, last, email, role, dept, id_number in USERS:
            user, created = User.objects.get_or_create(
                username=username,
                defaults={"first_name": first, "last_name": last, "email": email, "role": role,
                          "department": depts.get(dept), "id_number": id_number},
            )
            if created or options["reset"]:
                user.set_password(options["password"])      # stored as a salted PBKDF2 hash
                user.save()
            users[username] = user

        if Reservation.objects.exists():
            self.stdout.write(self.style.WARNING("Reservations already exist - skipping them. Use --reset to rebuild."))
        else:
            self._seed_reservations(resources, users)

        self.stdout.write(self.style.SUCCESS("Demo data ready."))
        self.stdout.write("Accounts (password for all: %s):" % options["password"])
        for username, *_rest, role, _dept, _id in USERS:
            self.stdout.write(f"  {username:16} {role}")

    def _seed_reservations(self, resources, users):
        rng = random.Random(2026)
        today = timezone.localdate()
        requesters = [users[u] for u in ("student1", "student2", "student3", "faculty1", "faculty2")]
        manager = users["facility.admin"]
        custodian = users["custodian1"]
        bookable = [r for r in resources.values() if r.status != Resource.Status.RETIRED]
        weights = {"Lecture Room 101": 5, "Computer Lab A": 6, "Computer Lab B": 4, "Innovation Conference Room": 3}

        created = []
        # ---- history: last 45 days (no overlaps: one block can only be used once per resource per day) ----
        for offset in range(45, 0, -1):
            day = today - timedelta(days=offset)
            if day.weekday() == 6:
                continue
            for res in bookable:
                taken = set()
                for _ in range(rng.choice([0, 0, 1, 1, 2]) + (1 if weights.get(res.name, 1) > 3 else 0)):
                    block = rng.choice(BLOCKS)
                    if block in taken:
                        continue
                    taken.add(block)
                    status = rng.choices(["COMPLETED", "APPROVED", "REJECTED", "CANCELLED"], [60, 15, 15, 10])[0]
                    who = rng.choice(requesters)
                    r = Reservation.objects.create(
                        resource=res, requester=who, start_time=local(day, block[0]), end_time=local(day, block[1]),
                        purpose=rng.choice(PURPOSES), attendees=min(res.capacity, rng.randint(1, 30)), status=status,
                        reviewed_by=manager if status != "CANCELLED" else None,
                        reviewed_at=local(day - timedelta(days=1), 15) if status != "CANCELLED" else None,
                        review_remarks="Schedule conflict with a class activity." if status == "REJECTED" else "",
                    )
                    Reservation.objects.filter(pk=r.pk).update(created_at=local(day - timedelta(days=rng.randint(2, 6)), rng.randint(8, 17)))
                    created.append(r)

        # ---- condition logs for completed equipment bookings ----
        for r in [c for c in created if c.status == "COMPLETED" and c.resource.category.kind == "EQUIPMENT"][:8]:
            EquipmentConditionLog.objects.create(
                resource=r.resource, reservation=r, logged_by=custodian,
                condition=rng.choice(["EXCELLENT", "GOOD", "GOOD", "FAIR"]), notes="Returned on time, cleaned and stored.",
            )

        # ---- upcoming: approved + pending ----
        for offset in range(1, 8):
            day = today + timedelta(days=offset)
            if day.weekday() == 6:
                continue
            for res in rng.sample(bookable, 6):
                block = rng.choice(BLOCKS)
                status = rng.choices(["APPROVED", "PENDING"], [55, 45])[0]
                Reservation.objects.create(
                    resource=res, requester=rng.choice(requesters), start_time=local(day, block[0]), end_time=local(day, block[1]),
                    purpose=rng.choice(PURPOSES), attendees=min(res.capacity, rng.randint(1, 25)), status=status,
                    reviewed_by=manager if status == "APPROVED" else None,
                    reviewed_at=timezone.now() - timedelta(hours=rng.randint(1, 20)) if status == "APPROVED" else None,
                )

        # ---- maintenance ----
        MaintenanceRequest.objects.create(
            resource=resources["Computer Lab B"], reported_by=users["faculty1"], title="Three workstations will not boot",
            description="Stations 12, 13 and 14 show a black screen after the BIOS logo.", priority="HIGH", status="IN_PROGRESS", assigned_to=custodian)
        MaintenanceRequest.objects.create(
            resource=resources["Lecture Room 204"], reported_by=users["student1"], title="Projector flickers",
            description="The ceiling projector flickers after about 20 minutes of use.", priority="MEDIUM")
        MaintenanceRequest.objects.create(
            resource=resources["Chemistry Laboratory"], reported_by=users["faculty2"], title="Eyewash station low flow",
            description="The eyewash station on the east wall has weak water pressure.", priority="URGENT")
        MaintenanceRequest.objects.create(
            resource=resources["Study Pod 3"], reported_by=users["student2"], title="Whiteboard markers missing",
            description="The marker tray is empty and the board needs cleaning.", priority="LOW", status="RESOLVED", resolved_at=timezone.now() - timedelta(days=2))
