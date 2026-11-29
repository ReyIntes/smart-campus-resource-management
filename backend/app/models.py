"""
Relational schema (Third Normal Form)

    Department 1---* User
    Building   1---* Resource
    ResourceCategory 1---* Resource
    Resource   1---* Reservation *---1 User (requester)      reviewed_by *---1 User
    Resource   1---* EquipmentConditionLog  (optional 1---1 Reservation)
    Resource   1---* MaintenanceRequest *---1 User (reported_by / assigned_to)
    User       1---* AuditLog

Every non-key attribute depends on the key, the whole key and nothing but the key:
building names live only in Building, category kind only in ResourceCategory,
department names only in Department, and so on.
"""

from django.conf import settings
from django.contrib.auth.models import AbstractUser, UserManager
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q
from django.utils import timezone


# ---------------------------------------------------------------------------
# Users and organisation
# ---------------------------------------------------------------------------
class Department(models.Model):
    name = models.CharField(max_length=120, unique=True)
    code = models.CharField(max_length=12, unique=True)

    class Meta:
        db_table = "campus_department"
        ordering = ["name"]

    def __str__(self):
        return f"{self.code} - {self.name}"


class CampusUserManager(UserManager):
    def create_superuser(self, username, email=None, password=None, **extra_fields):
        extra_fields.setdefault("role", User.Role.FACILITY_ADMIN)
        return super().create_superuser(username, email, password, **extra_fields)


class User(AbstractUser):
    class Role(models.TextChoices):
        STUDENT = "STUDENT", "Student"
        FACULTY = "FACULTY", "Faculty"
        FACILITY_ADMIN = "FACILITY_ADMIN", "Facility admin"
        CUSTODIAN = "CUSTODIAN", "Custodian"

    REQUESTER_ROLES = (Role.STUDENT, Role.FACULTY)
    MANAGER_ROLES = (Role.FACILITY_ADMIN, Role.CUSTODIAN)

    email = models.EmailField("email address", unique=True)
    role = models.CharField(max_length=20, choices=Role.choices, default=Role.STUDENT, db_index=True)
    department = models.ForeignKey(
        Department, null=True, blank=True, on_delete=models.SET_NULL, related_name="members"
    )
    id_number = models.CharField("student / employee ID", max_length=30, unique=True, null=True, blank=True)

    objects = CampusUserManager()

    class Meta:
        db_table = "campus_user"
        ordering = ["last_name", "first_name", "username"]

    @property
    def is_requester(self):
        return self.role in self.REQUESTER_ROLES and not self.is_superuser

    @property
    def is_manager(self):
        return self.is_superuser or self.role in self.MANAGER_ROLES

    @property
    def is_facility_admin(self):
        return self.is_superuser or self.role == self.Role.FACILITY_ADMIN

    @property
    def display_name(self):
        return self.get_full_name() or self.username

    def __str__(self):
        return self.display_name


# ---------------------------------------------------------------------------
# Facilities and equipment
# ---------------------------------------------------------------------------
class Building(models.Model):
    name = models.CharField(max_length=120, unique=True)
    code = models.CharField(max_length=12, unique=True)

    class Meta:
        db_table = "campus_building"
        ordering = ["name"]

    def __str__(self):
        return self.name


class ResourceCategory(models.Model):
    class Kind(models.TextChoices):
        ROOM = "ROOM", "Room"
        EQUIPMENT = "EQUIPMENT", "Equipment"

    name = models.CharField(max_length=80, unique=True)
    kind = models.CharField(max_length=12, choices=Kind.choices, default=Kind.ROOM)

    class Meta:
        db_table = "campus_resource_category"
        ordering = ["kind", "name"]
        verbose_name_plural = "resource categories"

    def __str__(self):
        return self.name


class Resource(models.Model):
    class Status(models.TextChoices):
        AVAILABLE = "AVAILABLE", "Available"
        MAINTENANCE = "MAINTENANCE", "Under maintenance"
        RETIRED = "RETIRED", "Retired"

    name = models.CharField(max_length=120)
    category = models.ForeignKey(ResourceCategory, on_delete=models.PROTECT, related_name="resources")
    building = models.ForeignKey(Building, on_delete=models.PROTECT, related_name="resources")
    location_detail = models.CharField("room / shelf", max_length=60, blank=True)
    capacity = models.PositiveIntegerField(default=1, validators=[MinValueValidator(1)])
    asset_tag = models.CharField(max_length=40, unique=True, null=True, blank=True)
    description = models.TextField(blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.AVAILABLE)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "campus_resource"
        ordering = ["building__name", "name"]
        constraints = [
            models.UniqueConstraint(fields=["name", "building"], name="uniq_resource_name_per_building"),
            models.CheckConstraint(check=Q(capacity__gte=1), name="resource_capacity_positive"),
        ]
        indexes = [
            models.Index(fields=["status"], name="idx_resource_status"),
            models.Index(fields=["category", "status"], name="idx_resource_cat_status"),
        ]

    @property
    def is_equipment(self):
        return self.category.kind == ResourceCategory.Kind.EQUIPMENT

    @property
    def is_bookable(self):
        return self.status == self.Status.AVAILABLE

    def __str__(self):
        return f"{self.name} ({self.building.code})"


# ---------------------------------------------------------------------------
# Reservations
# ---------------------------------------------------------------------------
class ReservationQuerySet(models.QuerySet):
    def active(self):
        """Statuses that hold a time slot."""
        return self.filter(status__in=Reservation.ACTIVE_STATUSES)

    def overlapping(self, resource, start, end, exclude_pk=None, statuses=None):
        """Reservations on `resource` that intersect [start, end)."""
        qs = self.filter(
            resource=resource,
            status__in=statuses or Reservation.ACTIVE_STATUSES,
            start_time__lt=end,
            end_time__gt=start,
        )
        if exclude_pk:
            qs = qs.exclude(pk=exclude_pk)
        return qs


class Reservation(models.Model):
    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        APPROVED = "APPROVED", "Approved"
        REJECTED = "REJECTED", "Rejected"
        CANCELLED = "CANCELLED", "Cancelled"
        COMPLETED = "COMPLETED", "Completed"

    ACTIVE_STATUSES = (Status.PENDING, Status.APPROVED)

    resource = models.ForeignKey(Resource, on_delete=models.PROTECT, related_name="reservations")
    requester = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="reservations")
    start_time = models.DateTimeField()
    end_time = models.DateTimeField()
    purpose = models.CharField(max_length=255)
    attendees = models.PositiveIntegerField(default=1, validators=[MinValueValidator(1)])
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="reviewed_reservations"
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    review_remarks = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = ReservationQuerySet.as_manager()

    class Meta:
        db_table = "campus_reservation"
        ordering = ["-start_time"]
        constraints = [
            models.CheckConstraint(check=Q(end_time__gt=models.F("start_time")), name="reservation_end_after_start"),
            models.CheckConstraint(check=Q(attendees__gte=1), name="reservation_attendees_positive"),
        ]
        indexes = [
            models.Index(fields=["resource", "start_time", "end_time"], name="idx_resv_resource_window"),
            models.Index(fields=["status", "start_time"], name="idx_resv_status_start"),
            models.Index(fields=["requester", "start_time"], name="idx_resv_requester_start"),
        ]

    @property
    def duration_hours(self):
        return round((self.end_time - self.start_time).total_seconds() / 3600, 2)

    @property
    def is_cancellable(self):
        return self.status in self.ACTIVE_STATUSES and self.start_time > timezone.now()

    @property
    def needs_condition_log(self):
        return self.status == self.Status.APPROVED and self.end_time <= timezone.now()

    def __str__(self):
        return f"{self.resource.name} {self.start_time:%Y-%m-%d %H:%M} ({self.status})"


# ---------------------------------------------------------------------------
# Equipment condition after use
# ---------------------------------------------------------------------------
class EquipmentConditionLog(models.Model):
    class Condition(models.TextChoices):
        EXCELLENT = "EXCELLENT", "Excellent"
        GOOD = "GOOD", "Good"
        FAIR = "FAIR", "Fair (minor wear)"
        DAMAGED = "DAMAGED", "Damaged"
        NEEDS_REPAIR = "NEEDS_REPAIR", "Needs repair"

    NEEDS_ATTENTION = (Condition.DAMAGED, Condition.NEEDS_REPAIR)

    resource = models.ForeignKey(Resource, on_delete=models.CASCADE, related_name="condition_logs")
    reservation = models.OneToOneField(
        Reservation, null=True, blank=True, on_delete=models.SET_NULL, related_name="condition_log"
    )
    logged_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="condition_logs")
    condition = models.CharField(max_length=14, choices=Condition.choices)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "campus_condition_log"
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["resource", "-created_at"], name="idx_condlog_resource_date")]

    def __str__(self):
        return f"{self.resource.name}: {self.get_condition_display()}"


# ---------------------------------------------------------------------------
# Facility maintenance
# ---------------------------------------------------------------------------
class MaintenanceRequest(models.Model):
    class Priority(models.TextChoices):
        LOW = "LOW", "Low"
        MEDIUM = "MEDIUM", "Medium"
        HIGH = "HIGH", "High"
        URGENT = "URGENT", "Urgent"

    class Status(models.TextChoices):
        OPEN = "OPEN", "Open"
        IN_PROGRESS = "IN_PROGRESS", "In progress"
        RESOLVED = "RESOLVED", "Resolved"

    resource = models.ForeignKey(Resource, on_delete=models.CASCADE, related_name="maintenance_requests")
    reported_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="maintenance_requests")
    assigned_to = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="assigned_maintenance"
    )
    title = models.CharField(max_length=140)
    description = models.TextField()
    priority = models.CharField(max_length=8, choices=Priority.choices, default=Priority.MEDIUM)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.OPEN)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "campus_maintenance_request"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["status", "priority"], name="idx_maint_status_priority"),
            models.Index(fields=["resource", "status"], name="idx_maint_resource_status"),
        ]

    def __str__(self):
        return f"{self.title} [{self.get_status_display()}]"


# ---------------------------------------------------------------------------
# Security / audit trail (extra credit)
# ---------------------------------------------------------------------------
class AuditLog(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="audit_entries")
    username = models.CharField(max_length=150, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    action = models.CharField(max_length=80)
    method = models.CharField(max_length=8, blank=True)
    path = models.CharField(max_length=255, blank=True)
    status_code = models.PositiveSmallIntegerField(null=True, blank=True)
    details = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        db_table = "campus_audit_log"
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["action", "-created_at"], name="idx_audit_action_date")]

    def __str__(self):
        return f"{self.created_at:%Y-%m-%d %H:%M} {self.action} {self.username or 'anonymous'}"


class Notification(models.Model):
    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notifications"
    )
    kind = models.CharField(max_length=32)
    title = models.CharField(max_length=120)
    message = models.CharField(max_length=500)
    url = models.CharField(max_length=255)
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "campus_notification"
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["recipient", "read_at", "-created_at"], name="idx_notify_recipient_read"),
        ]

    def __str__(self):
        return f"{self.title} -> {self.recipient}"
