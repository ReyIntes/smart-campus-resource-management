from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import (
    AuditLog, Building, Department, EquipmentConditionLog, MaintenanceRequest,
    Reservation, Resource, ResourceCategory, User,
)


@admin.register(User)
class CampusUserAdmin(UserAdmin):
    fieldsets = UserAdmin.fieldsets + (("Campus", {"fields": ("role", "department", "id_number")}),)
    add_fieldsets = UserAdmin.add_fieldsets + (("Campus", {"fields": ("email", "role", "department", "id_number")}),)
    list_display = ("username", "email", "role", "department", "is_active")
    list_filter = ("role", "department", "is_active")


@admin.register(Resource)
class ResourceAdmin(admin.ModelAdmin):
    list_display = ("name", "category", "building", "capacity", "status")
    list_filter = ("status", "category", "building")
    search_fields = ("name", "asset_tag")


@admin.register(Reservation)
class ReservationAdmin(admin.ModelAdmin):
    list_display = ("resource", "requester", "start_time", "end_time", "status")
    list_filter = ("status", "resource__category")
    date_hierarchy = "start_time"


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ("created_at", "action", "username", "ip_address", "status_code")
    list_filter = ("action",)
    readonly_fields = [f.name for f in AuditLog._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


admin.site.register([Department, Building, ResourceCategory, EquipmentConditionLog, MaintenanceRequest])
