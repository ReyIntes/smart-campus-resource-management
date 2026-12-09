from django.urls import path

from . import api, exports, views

urlpatterns = [
    # --- authentication ---
    path("login/", views.SignInView.as_view(), name="login"),
    path("logout/", views.SignOutView.as_view(), name="logout"),
    path("register/", views.register, name="register"),
    path("terms-and-conditions/", views.terms_and_conditions, name="terms_and_conditions"),
    path("cookie-policy/", views.cookie_policy, name="cookie_policy"),
    path("privacy-policy/", views.privacy_policy, name="privacy_policy"),

    # --- requester pages ---
    path("", views.home, name="home"),
    path("resources/", views.resource_list, name="resource_list"),
    path("resources/<int:pk>/", views.resource_detail, name="resource_detail"),
    path("reservations/", views.my_reservations, name="my_reservations"),
    path("reservations/create/", views.reservation_create, name="reservation_create"),
    path("maintenance/", views.maintenance_list, name="maintenance_list"),

    # --- manager pages ---
    path("manage/dashboard/", views.manage_dashboard, name="manage_dashboard"),
    path("manage/reservations/", views.manage_reservations, name="manage_reservations"),
    path("manage/resources/", views.manage_resources, name="manage_resources"),
    path("manage/resources/new/", views.resource_create, name="resource_create"),
    path("manage/resources/<int:pk>/edit/", views.resource_edit, name="resource_edit"),
    path("manage/conditions/", views.manage_conditions, name="manage_conditions"),
    path("manage/conditions/new/", views.condition_create, name="condition_create"),
    path("manage/maintenance/", views.manage_maintenance, name="manage_maintenance"),
    path("manage/reports/", views.manage_reports, name="manage_reports"),
    path("manage/reports/reservations.csv", exports.export_reservations_csv, name="export_csv"),
    path("manage/reports/utilization.pdf", exports.export_utilization_pdf, name="export_pdf"),
    path("manage/audit/", views.manage_audit, name="manage_audit"),

    # --- JSON API (fetch) ---
    path("api/notifications/", api.api_notifications, name="api_notifications"),
    path("api/notifications/read/", api.api_notification_read, name="api_notification_read"),
    path("api/resources/", api.api_resources, name="api_resources"),
    path("api/availability/", api.api_availability, name="api_availability"),
    path("api/calendar/", api.api_calendar, name="api_calendar"),
    path("api/day-schedule/", api.api_day_schedule, name="api_day_schedule"),
    path("api/my-reservations/", api.api_my_reservations, name="api_my_reservations"),
    path("api/reservations/<int:pk>/cancel/", api.api_reservation_cancel, name="api_reservation_cancel"),
    path("api/manage/reservations/<int:pk>/review/", api.api_review, name="api_review"),
    path("api/manage/resources/<int:pk>/status/", api.api_resource_status, name="api_resource_status"),
    path("api/manage/resources/<int:pk>/delete/", api.api_resource_delete, name="api_resource_delete"),
    path("api/manage/maintenance/<int:pk>/status/", api.api_maintenance_status, name="api_maintenance_status"),
    path("api/manage/stats/", api.api_stats, name="api_stats"),
]
