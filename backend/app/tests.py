"""
Automated tests. Run with:  python manage.py test app -v 2

Covers the grading checklist: RBAC (redirect / 403), overlap prevention, server-side validation,
CSRF, XSS escaping, password hashing, rate limiting, audit log, JSON APIs, exports and page rendering.
"""
import json
import os
from datetime import datetime, time, timedelta

from django.core.cache import cache
from django.core.management import call_command
import threading
import unittest

from django.db import IntegrityError, connection, connections, transaction
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from . import services
from .models import (
    AuditLog, Building, Department, EquipmentConditionLog, MaintenanceRequest,
    Notification, Reservation, Resource, ResourceCategory, User,
)

PASSWORD = "Str0ng-Pass-2026!"


def slot(days=1, start_hour=9, end_hour=10):
    day = timezone.localdate() + timedelta(days=days)
    return (timezone.make_aware(datetime.combine(day, time(start_hour))),
            timezone.make_aware(datetime.combine(day, time(end_hour))))


def local_input(dt):
    return timezone.localtime(dt).strftime("%Y-%m-%dT%H:%M")


class BaseTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.dept = Department.objects.create(name="Computing", code="CCS")
        cls.building = Building.objects.create(name="Engineering Building", code="ENG")
        cls.room_cat = ResourceCategory.objects.create(name="Lecture Room", kind="ROOM")
        cls.eq_cat = ResourceCategory.objects.create(name="Projector", kind="EQUIPMENT")
        cls.room = Resource.objects.create(name="Room 101", category=cls.room_cat, building=cls.building, capacity=30)
        cls.projector = Resource.objects.create(name="Projector P-1", category=cls.eq_cat, building=cls.building, asset_tag="AV-1")
        mk = lambda u, r, **kw: User.objects.create_user(username=u, email=f"{u}@x.test", password=PASSWORD, role=r, first_name=u.title(), last_name="Test", **kw)
        cls.student = mk("student", "STUDENT", id_number="2024-0001")
        cls.student2 = mk("student2", "STUDENT", id_number="2024-0002")
        cls.faculty = mk("faculty", "FACULTY", id_number="E-0001")
        cls.admin = mk("fadmin", "FACILITY_ADMIN", id_number="E-0002")
        cls.custodian = mk("custodian", "CUSTODIAN", id_number="E-0003")

    def setUp(self):
        cache.clear()

    def login(self, user, client=None):
        client = client or self.client
        self.assertTrue(client.login(username=user.username, password=PASSWORD))
        return client

    def book_payload(self, resource=None, start=None, end=None, purpose="Group study session", attendees=5):
        s, e = (start, end) if start else slot()
        return {"resource": (resource or self.room).pk, "start_time": local_input(s), "end_time": local_input(e),
                "purpose": purpose, "attendees": attendees}

    def post_json(self, url, data, client=None):
        return (client or self.client).post(url, json.dumps(data), content_type="application/json")

    def make_reservation(self, user=None, resource=None, start=None, end=None, status="PENDING"):
        s, e = (start, end) if start else slot()
        return Reservation.objects.create(resource=resource or self.room, requester=user or self.student, start_time=s,
                                          end_time=e, purpose="Seeded booking", attendees=2, status=status)


# ---------------------------------------------------------------------------
class RoleBasedAccessTests(BaseTestCase):
    def test_policy_pages_are_public_and_render_draft_notice(self):
        for name, title in (
            ("terms_and_conditions", "Terms and Conditions"),
            ("cookie_policy", "Cookie Policy"),
            ("privacy_policy", "Privacy Policy"),
        ):
            with self.subTest(page=name):
                response = self.client.get(reverse(name))
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, title)
                self.assertContains(response, "Draft for review")

    def test_anonymous_users_are_redirected_to_login(self):
        for name in ("home", "resource_list", "my_reservations", "manage_dashboard", "api_resources", "manage_audit"):
            resp = self.client.get(reverse(name))
            self.assertEqual(resp.status_code, 302, name)
            self.assertIn("/login/", resp["Location"], name)

    def test_anonymous_post_is_redirected_not_executed(self):
        resp = self.client.post(reverse("reservation_create"), self.book_payload())
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(Reservation.objects.count(), 0)

    def test_requesters_get_403_on_manager_pages_and_apis(self):
        self.login(self.student)
        for name in ("manage_dashboard", "manage_reservations", "manage_resources", "manage_conditions",
                     "manage_maintenance", "manage_reports", "manage_audit", "resource_create", "export_csv"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 403, name)
        resp = self.client.get(reverse("api_stats"))
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(resp["Content-Type"], "application/json")
        self.assertEqual(self.post_json(reverse("api_review", args=[1]), {"action": "approve"}).status_code, 403)

    def test_custodian_cannot_use_admin_only_pages(self):
        self.login(self.custodian)
        self.assertEqual(self.client.get(reverse("manage_dashboard")).status_code, 200)
        for name in ("manage_audit", "resource_create"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 403, name)
        self.assertEqual(self.client.get(reverse("resource_edit", args=[self.room.pk])).status_code, 403)
        self.assertEqual(self.client.post(reverse("api_resource_delete", args=[self.room.pk])).status_code, 403)

    def test_breadcrumb_matches_active_navigation_item(self):
        self.login(self.admin)
        response = self.client.get(reverse("manage_reports"))
        self.assertContains(
            response,
            '<nav class="portal-breadcrumb" aria-label="Breadcrumb"><span>Reports</span></nav>',
        )

    def test_managers_cannot_use_requester_only_pages(self):
        self.login(self.admin)
        for name in ("my_reservations", "maintenance_list"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 403, name)
        self.assertEqual(self.client.post(reverse("reservation_create"), self.book_payload()).status_code, 403)

    def test_home_redirects_managers_to_dashboard(self):
        self.login(self.admin)
        self.assertRedirects(self.client.get(reverse("home")), reverse("manage_dashboard"))

    def test_admin_reaches_everything(self):
        self.login(self.admin)
        for name in ("manage_dashboard", "manage_reservations", "manage_resources", "resource_create", "manage_conditions",
                     "condition_create", "manage_maintenance", "manage_reports", "manage_audit"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)

    def test_access_denied_is_audited(self):
        self.login(self.student)
        self.client.get(reverse("manage_audit"))
        entry = AuditLog.objects.get(action="ACCESS_DENIED")
        self.assertEqual(entry.username, "student")
        self.assertEqual(entry.status_code, 403)
        self.assertIsNotNone(entry.ip_address)

    def test_login_next_cannot_redirect_off_site(self):
        resp = self.client.post(reverse("login") + "?next=https://evil.example/", {"username": "student", "password": PASSWORD, "next": "https://evil.example/"})
        self.assertEqual(resp.status_code, 302)
        self.assertFalse(resp["Location"].startswith("http"))


# ---------------------------------------------------------------------------
class SecurityTests(BaseTestCase):
    def test_passwords_are_stored_as_salted_pbkdf2_hashes(self):
        self.assertTrue(self.student.password.startswith("pbkdf2_sha256$"))
        self.assertNotIn(PASSWORD, self.student.password)

    def test_csrf_is_enforced_on_state_changing_requests(self):
        client = Client(enforce_csrf_checks=True)
        client.login(username="student", password=PASSWORD)
        self.assertEqual(client.post(reverse("reservation_create"), self.book_payload()).status_code, 403)
        self.assertEqual(Reservation.objects.count(), 0)
        page = client.get(reverse("resource_detail", args=[self.room.pk]))
        token = page.cookies["csrftoken"].value
        ok = client.post(reverse("reservation_create"), self.book_payload(), HTTP_X_CSRFTOKEN=token, HTTP_X_REQUESTED_WITH="XMLHttpRequest")
        self.assertEqual(ok.status_code, 201)

    def test_logout_requires_post(self):
        self.login(self.student)
        self.assertEqual(self.client.get(reverse("logout")).status_code, 405)
        self.assertEqual(self.client.post(reverse("logout")).status_code, 302)

    def test_user_text_is_escaped_in_html(self):
        evil = "<script>alert('xss')</script> study"
        self.make_reservation().purpose  # warm
        res = self.make_reservation(start=slot(2)[0], end=slot(2)[1])
        Reservation.objects.filter(pk=res.pk).update(purpose=evil)
        self.login(self.student)
        body = self.client.get(reverse("my_reservations") + "?tab=all").content.decode()
        self.assertNotIn("<script>alert", body)
        self.assertIn("&lt;script&gt;", body)

    def test_json_api_returns_text_not_html(self):
        res = self.make_reservation()
        Reservation.objects.filter(pk=res.pk).update(purpose="<img src=x onerror=alert(1)>")
        self.login(self.student)
        data = self.client.get(reverse("api_my_reservations")).json()
        self.assertEqual(data["results"][0]["purpose"], "<img src=x onerror=alert(1)>")   # raw text; JS uses textContent

    @override_settings(RATE_LIMIT_REQUESTS=5, RATE_LIMIT_WINDOW_SECONDS=60)
    def test_rate_limit_returns_429_and_is_logged_once(self):
        self.login(self.student)
        codes = [self.client.get(reverse("api_resources")).status_code for _ in range(8)]
        self.assertEqual(codes[:5], [200] * 5)
        self.assertTrue(all(c == 429 for c in codes[5:]))
        self.assertEqual(AuditLog.objects.filter(action="RATE_LIMITED").count(), 1)

    @override_settings(LOGIN_RATE_LIMIT_ATTEMPTS=3)
    def test_repeated_failed_logins_are_blocked(self):
        for _ in range(3):
            self.assertEqual(self.client.post(reverse("login"), {"username": "student", "password": "wrong"}).status_code, 200)
        self.assertEqual(self.client.post(reverse("login"), {"username": "student", "password": PASSWORD}).status_code, 429)
        self.assertEqual(AuditLog.objects.filter(action="LOGIN_FAILED").count(), 3)

    def test_login_success_is_audited(self):
        self.client.post(reverse("login"), {"username": "student", "password": PASSWORD})
        self.assertTrue(AuditLog.objects.filter(action="LOGIN_SUCCESS", username="student").exists())

    def test_security_headers_present(self):
        self.login(self.student)
        resp = self.client.get(reverse("home"))
        self.assertEqual(resp["X-Frame-Options"], "DENY")
        self.assertEqual(resp["X-Content-Type-Options"], "nosniff")

    def test_sql_injection_attempt_in_search_is_harmless(self):
        self.login(self.student)
        resp = self.client.get(reverse("api_resources"), {"q": "'; DROP TABLE campus_resource; --"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["count"], 0)
        self.assertTrue(Resource.objects.exists())


# ---------------------------------------------------------------------------
class RegistrationTests(BaseTestCase):
    def payload(self, **over):
        data = {"first_name": "Nina", "last_name": "Lopez", "username": "nina", "email": "nina@x.test", "role": "STUDENT",
                "department": self.dept.pk, "id_number": "2025-1111", "password1": PASSWORD, "password2": PASSWORD}
        data.update(over)
        return data

    def test_student_can_register_and_is_signed_in(self):
        resp = self.client.post(reverse("register"), self.payload())
        self.assertRedirects(resp, reverse("home"))
        self.assertEqual(User.objects.get(username="nina").role, "STUDENT")

    def test_cannot_register_as_manager(self):
        resp = self.client.post(reverse("register"), self.payload(role="FACILITY_ADMIN"))
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(User.objects.filter(username="nina").exists())

    def test_duplicate_email_weak_password_and_mismatch_rejected(self):
        self.assertFalse(User.objects.filter(username="nina").exists())
        self.client.post(reverse("register"), self.payload(email="STUDENT@x.test"))
        self.client.post(reverse("register"), self.payload(password1="12345678", password2="12345678"))
        self.client.post(reverse("register"), self.payload(password2="Different-Pass-1!"))
        self.client.post(reverse("register"), self.payload(id_number="!!"))
        self.assertFalse(User.objects.filter(username="nina").exists())


# ---------------------------------------------------------------------------
class ReservationRuleTests(BaseTestCase):
    def create(self, **kw):
        self.login(self.student)
        return self.client.post(reverse("reservation_create"), self.book_payload(**kw), HTTP_X_REQUESTED_WITH="XMLHttpRequest")

    def test_valid_booking_is_created_pending(self):
        resp = self.create()
        self.assertEqual(resp.status_code, 201)
        res = Reservation.objects.get()
        self.assertEqual((res.status, res.requester), ("PENDING", self.student))

    def test_exact_overlap_is_rejected(self):
        self.create()
        resp = self.create()
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(Reservation.objects.count(), 1)

    def test_partial_overlaps_are_rejected(self):
        self.make_reservation(start=slot()[0], end=slot(1, 9, 11)[1])           # 9-11
        for s, e in ((8, 10), (10, 12), (9, 10), (8, 12), (10, 11)):
            resp = self.create(start=slot(1, s, e)[0], end=slot(1, s, e)[1])
            self.assertEqual(resp.status_code, 409, (s, e))

    def test_back_to_back_bookings_are_allowed(self):
        self.make_reservation(start=slot(1, 9, 11)[0], end=slot(1, 9, 11)[1])
        self.assertEqual(self.create(start=slot(1, 11, 12)[0], end=slot(1, 11, 12)[1]).status_code, 201)
        self.assertEqual(self.create(start=slot(1, 8, 9)[0], end=slot(1, 8, 9)[1]).status_code, 201)

    def test_same_time_on_other_resource_is_fine(self):
        self.create()
        self.assertEqual(self.create(resource=self.projector).status_code, 201)

    def test_rejected_and_cancelled_slots_can_be_rebooked(self):
        for status in ("REJECTED", "CANCELLED"):
            res = self.make_reservation(status=status)
            self.assertEqual(self.create().status_code, 201, status)
            Reservation.objects.exclude(pk=res.pk).delete()
            res.delete()

    def test_rule_violations_return_400_with_field_errors(self):
        past = (timezone.now() - timedelta(days=1))
        cases = {
            "past start": dict(start=past, end=past + timedelta(hours=1)),
            "end before start": dict(start=slot(1, 11, 12)[0], end=slot(1, 9, 10)[1]),
            "before opening": dict(start=slot(1, 5, 6)[0], end=slot(1, 5, 6)[1]),
            "after closing": dict(start=slot(1, 20, 22)[0], end=slot(1, 20, 22)[1]),
            "too long": dict(start=slot(1, 8, 18)[0], end=slot(1, 8, 18)[1]),
            "crosses midnight": dict(start=slot(1, 20, 20)[0], end=slot(2, 8, 8)[1]),
            "too far ahead": dict(start=slot(400)[0], end=slot(400)[1]),
        }
        for label, kw in cases.items():
            resp = self.create(**kw)
            self.assertIn(resp.status_code, (400, 409), label)
        self.assertEqual(Reservation.objects.count(), 0)

    def test_missing_and_bad_fields_are_rejected_server_side(self):
        self.login(self.student)
        base = self.book_payload()
        for bad in ({"purpose": "hi"}, {"purpose": ""}, {"attendees": 0}, {"attendees": "abc"}, {"start_time": "nonsense"}, {"resource": 99999}):
            data = {**base, **bad}
            resp = self.client.post(reverse("reservation_create"), data, HTTP_X_REQUESTED_WITH="XMLHttpRequest")
            self.assertEqual(resp.status_code, 400, bad)
            self.assertTrue(resp.json()["errors"])

    def test_room_capacity_is_enforced(self):
        self.assertEqual(self.create(attendees=31).status_code, 400)
        self.assertEqual(self.create(attendees=30).status_code, 201)

    def test_resource_under_maintenance_cannot_be_booked(self):
        Resource.objects.filter(pk=self.room.pk).update(status="MAINTENANCE")
        self.assertEqual(self.create().status_code, 400)

    def test_non_ajax_form_post_redirects_with_message(self):
        self.login(self.student)
        resp = self.client.post(reverse("reservation_create"), self.book_payload())
        self.assertRedirects(resp, reverse("my_reservations"))
        resp = self.client.post(reverse("reservation_create"), self.book_payload())      # conflict
        self.assertRedirects(resp, reverse("resource_detail", args=[self.room.pk]))

    def test_database_check_constraint_blocks_inverted_times(self):
        s, e = slot()
        with self.assertRaises(IntegrityError), transaction.atomic():
            Reservation.objects.create(resource=self.room, requester=self.student, start_time=e, end_time=s, purpose="bad bad")

    def test_service_layer_blocks_overlap_directly(self):
        s, e = slot()
        services.create_reservation(requester=self.student, resource=self.room, start=s, end=e, purpose="First one")
        with self.assertRaises(services.BookingError):
            services.create_reservation(requester=self.student2, resource=self.room, start=s, end=e, purpose="Second one")

    def test_cancel_own_reservation_only(self):
        res = self.make_reservation()
        self.login(self.student2)
        self.assertEqual(self.client.post(reverse("api_reservation_cancel", args=[res.pk])).status_code, 403)
        self.login(self.student)
        resp = self.client.post(reverse("api_reservation_cancel", args=[res.pk]))
        self.assertEqual(resp.status_code, 200)
        res.refresh_from_db()
        self.assertEqual(res.status, "CANCELLED")
        self.assertEqual(self.client.post(reverse("api_reservation_cancel", args=[res.pk])).status_code, 409)

    def test_past_reservation_cannot_be_cancelled(self):
        past = timezone.now() - timedelta(days=2)
        res = self.make_reservation(start=past, end=past + timedelta(hours=1), status="APPROVED")
        self.login(self.student)
        self.assertEqual(self.client.post(reverse("api_reservation_cancel", args=[res.pk])).status_code, 409)


# ---------------------------------------------------------------------------
class ReviewWorkflowTests(BaseTestCase):
    def review(self, res, action, remarks="", user=None):
        self.login(user or self.admin)
        return self.post_json(reverse("api_review", args=[res.pk]), {"action": action, "remarks": remarks})

    def test_approve_and_reject_by_admin_and_custodian(self):
        a, b = self.make_reservation(), self.make_reservation(start=slot(2)[0], end=slot(2)[1])
        self.assertEqual(self.review(a, "approve").status_code, 200)
        resp = self.review(b, "reject", "Room is closed for exams", user=self.custodian)
        self.assertEqual(resp.status_code, 200)
        a.refresh_from_db(); b.refresh_from_db()
        self.assertEqual((a.status, a.reviewed_by), ("APPROVED", self.admin))
        self.assertEqual((b.status, b.review_remarks), ("REJECTED", "Room is closed for exams"))
        self.assertEqual(resp.json()["pending_count"], 0)

    def test_reject_needs_a_reason(self):
        res = self.make_reservation()
        self.assertEqual(self.review(res, "reject", "no").status_code, 400)
        res.refresh_from_db()
        self.assertEqual(res.status, "PENDING")

    def test_cannot_review_twice_or_with_unknown_action(self):
        res = self.make_reservation()
        self.assertEqual(self.review(res, "approve").status_code, 200)
        self.assertEqual(self.review(res, "reject", "Changed my mind").status_code, 409)
        other = self.make_reservation(start=slot(3)[0], end=slot(3)[1])
        self.assertEqual(self.review(other, "explode").status_code, 400)

    def test_approval_blocked_when_slot_already_approved(self):
        self.make_reservation(status="APPROVED")
        if connection.vendor == "postgresql":
            # PostgreSQL's EXCLUDE constraint refuses the duplicate before it can even be stored.
            with self.assertRaises(IntegrityError), transaction.atomic():
                self.make_reservation(user=self.student2)
            return
        dup = self.make_reservation(user=self.student2)            # forced duplicate (as if created before approval)
        resp = self.review(dup, "approve")
        self.assertEqual(resp.status_code, 409)
        dup.refresh_from_db()
        self.assertEqual(dup.status, "PENDING")

    def test_invalid_json_is_rejected(self):
        res = self.make_reservation()
        self.login(self.admin)
        resp = self.client.post(reverse("api_review", args=[res.pk]), "not json", content_type="application/json")
        self.assertEqual(resp.status_code, 400)

    def test_admin_actions_are_audited_with_ip(self):
        res = self.make_reservation()
        self.review(res, "approve")
        entry = AuditLog.objects.get(action="RESERVATION_APPROVE")
        self.assertEqual((entry.username, entry.status_code), ("fadmin", 200))
        self.assertTrue(entry.ip_address)
        self.assertIn(str(res.pk), entry.details)

    def test_review_page_lists_and_filters(self):
        self.make_reservation()
        self.login(self.admin)
        self.assertContains(self.client.get(reverse("manage_reservations")), "Approve")
        self.assertContains(self.client.get(reverse("manage_reservations"), {"status": "ALL", "q": "student"}), "Student")


# ---------------------------------------------------------------------------
class NotificationTests(BaseTestCase):
    def test_reservation_submission_and_review_notify_the_right_users(self):
        reservation = services.create_reservation(
            requester=self.student,
            resource=self.room,
            start=slot()[0],
            end=slot()[1],
            purpose="Notification test",
            attendees=2,
        )

        self.login(self.admin)
        manager_feed = self.client.get(reverse("api_notifications")).json()
        self.assertEqual(manager_feed["notifications"][0]["title"], "New reservation request")

        response = self.post_json(
            reverse("api_review", args=[reservation.pk]),
            {"action": "approve"},
        )
        self.assertEqual(response.status_code, 200)

        self.login(self.student)
        requester_feed = self.client.get(reverse("api_notifications")).json()
        self.assertEqual(requester_feed["notifications"][0]["title"], "Reservation approved")
        self.assertIn(self.room.name, requester_feed["notifications"][0]["message"])

    def test_maintenance_report_and_status_changes_create_notifications(self):
        self.login(self.student)
        response = self.client.post(reverse("maintenance_list"), {
            "resource": self.room.pk,
            "title": "Broken chair",
            "description": "Two chairs are broken.",
            "priority": "LOW",
        })
        self.assertEqual(response.status_code, 302)
        maintenance_request = MaintenanceRequest.objects.get()

        self.login(self.custodian)
        manager_feed = self.client.get(reverse("api_notifications")).json()
        self.assertEqual(manager_feed["notifications"][0]["title"], "New maintenance report")
        self.assertEqual(
            self.post_json(
                reverse("api_maintenance_status", args=[maintenance_request.pk]),
                {"status": "IN_PROGRESS"},
            ).status_code,
            200,
        )

        self.login(self.student)
        requester_feed = self.client.get(reverse("api_notifications")).json()
        self.assertEqual(requester_feed["notifications"][0]["title"], "Maintenance report updated")

    def test_notifications_are_private_and_can_be_marked_read(self):
        own = Notification.objects.create(
            recipient=self.student,
            kind="reservation",
            title="Your reservation",
            message="A reservation update.",
            url=reverse("my_reservations"),
        )
        other = Notification.objects.create(
            recipient=self.student2,
            kind="reservation",
            title="Private to another user",
            message="This should not be visible.",
            url=reverse("my_reservations"),
        )
        self.login(self.student)

        feed = self.client.get(reverse("api_notifications"))
        self.assertEqual(feed.status_code, 200)
        self.assertEqual(feed.json()["unread_count"], 1)
        self.assertEqual([item["id"] for item in feed.json()["notifications"]], [own.pk])

        other_attempt = self.post_json(reverse("api_notification_read"), {"id": other.pk})
        self.assertEqual(other_attempt.status_code, 200)
        self.assertEqual(other_attempt.json()["unread_count"], 1)
        other.refresh_from_db()
        self.assertIsNone(other.read_at)

        marked = self.post_json(reverse("api_notification_read"), {"id": own.pk})
        self.assertEqual(marked.status_code, 200)
        self.assertEqual(marked.json()["unread_count"], 0)
        own.refresh_from_db()
        other.refresh_from_db()
        self.assertIsNotNone(own.read_at)
        self.assertIsNone(other.read_at)

    def test_read_all_marks_only_current_users_notifications(self):
        notification = Notification.objects.create(
            recipient=self.student,
            kind="maintenance",
            title="Report update",
            message="Resolved.",
            url=reverse("maintenance_list"),
        )
        self.login(self.student)
        response = self.post_json(reverse("api_notification_read"), {"all": True})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["unread_count"], 0)
        notification.refresh_from_db()
        self.assertIsNotNone(notification.read_at)


# ---------------------------------------------------------------------------
class ResourceManagementTests(BaseTestCase):
    def test_admin_crud(self):
        self.login(self.admin)
        data = {"name": "Lab C", "category": self.room_cat.pk, "building": self.building.pk, "capacity": 20,
                "location_detail": "Room 9", "asset_tag": "", "description": "x", "status": "AVAILABLE"}
        self.assertRedirects(self.client.post(reverse("resource_create"), data), reverse("manage_resources"))
        lab = Resource.objects.get(name="Lab C")
        self.assertIsNone(lab.asset_tag)
        self.client.post(reverse("resource_create"), {**data, "name": "Lab D"})          # second blank tag must not clash
        self.assertEqual(Resource.objects.filter(asset_tag__isnull=True).count(), 3)
        self.client.post(reverse("resource_edit", args=[lab.pk]), {**data, "capacity": 25})
        lab.refresh_from_db(); self.assertEqual(lab.capacity, 25)
        self.assertEqual(self.client.post(reverse("api_resource_delete", args=[lab.pk])).status_code, 200)
        self.assertFalse(Resource.objects.filter(pk=lab.pk).exists())

    def test_resource_form_validation(self):
        self.login(self.admin)
        bad = {"name": "", "category": "", "building": "", "capacity": 0, "status": "AVAILABLE"}
        self.assertEqual(self.client.post(reverse("resource_create"), bad).status_code, 200)
        dup = {"name": "Room 101", "category": self.room_cat.pk, "building": self.building.pk, "capacity": 5, "status": "AVAILABLE"}
        self.assertEqual(self.client.post(reverse("resource_create"), dup).status_code, 200)

    def test_cannot_delete_resource_with_history(self):
        self.make_reservation()
        self.login(self.admin)
        resp = self.client.delete(reverse("api_resource_delete", args=[self.room.pk]))
        self.assertEqual(resp.status_code, 409)
        self.assertTrue(Resource.objects.filter(pk=self.room.pk).exists())

    def test_status_toggle_by_custodian(self):
        self.login(self.custodian)
        resp = self.post_json(reverse("api_resource_status", args=[self.room.pk]), {"status": "MAINTENANCE"})
        self.assertEqual(resp.status_code, 200)
        self.room.refresh_from_db(); self.assertEqual(self.room.status, "MAINTENANCE")
        self.assertEqual(self.post_json(reverse("api_resource_status", args=[self.room.pk]), {"status": "RETIRED"}).status_code, 400)


# ---------------------------------------------------------------------------
class ConditionAndMaintenanceTests(BaseTestCase):
    def test_good_condition_completes_reservation(self):
        past = timezone.now() - timedelta(days=1)
        res = self.make_reservation(resource=self.projector, start=past, end=past + timedelta(hours=1), status="APPROVED")
        self.login(self.custodian)
        resp = self.client.post(reverse("condition_create"), {"resource": self.projector.pk, "reservation": res.pk, "condition": "GOOD", "notes": ""})
        self.assertRedirects(resp, reverse("manage_conditions"))
        res.refresh_from_db()
        self.assertEqual(res.status, "COMPLETED")
        self.assertFalse(MaintenanceRequest.objects.exists())

    def test_damage_pauses_resource_and_opens_request(self):
        self.login(self.custodian)
        self.client.post(reverse("condition_create"), {"resource": self.projector.pk, "condition": "DAMAGED", "notes": "Lens cracked"})
        self.projector.refresh_from_db()
        self.assertEqual(self.projector.status, "MAINTENANCE")
        req = MaintenanceRequest.objects.get()
        self.assertEqual((req.priority, req.status), ("HIGH", "OPEN"))

    def test_damage_requires_notes(self):
        self.login(self.custodian)
        resp = self.client.post(reverse("condition_create"), {"resource": self.projector.pk, "condition": "DAMAGED", "notes": ""})
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(EquipmentConditionLog.objects.exists())

    def test_student_reports_problem_and_custodian_resolves_it(self):
        self.login(self.student)
        resp = self.client.post(reverse("maintenance_list"), {"resource": self.room.pk, "title": "Broken chair", "description": "Two chairs are broken.", "priority": "LOW"})
        self.assertRedirects(resp, reverse("maintenance_list"))
        req = MaintenanceRequest.objects.get()
        self.login(self.custodian)
        r = self.post_json(reverse("api_maintenance_status", args=[req.pk]), {"status": "IN_PROGRESS"})
        self.assertEqual(r.status_code, 200)
        self.room.refresh_from_db(); self.assertEqual(self.room.status, "MAINTENANCE")
        r = self.post_json(reverse("api_maintenance_status", args=[req.pk]), {"status": "RESOLVED"})
        self.assertEqual(r.json()["resource_status"], "Available")
        self.room.refresh_from_db(); self.assertEqual(self.room.status, "AVAILABLE")
        self.assertEqual(self.post_json(reverse("api_maintenance_status", args=[req.pk]), {"status": "BOGUS"}).status_code, 400)

    def test_maintenance_form_validation(self):
        self.login(self.student)
        resp = self.client.post(reverse("maintenance_list"), {"resource": self.room.pk, "title": "x", "description": "short", "priority": "LOW"})
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(MaintenanceRequest.objects.exists())


# ---------------------------------------------------------------------------
class ApiTests(BaseTestCase):
    def test_resource_search_and_filters(self):
        self.login(self.student)
        self.assertEqual(self.client.get(reverse("api_resources"), {"q": "room"}).json()["count"], 1)
        self.assertEqual(self.client.get(reverse("api_resources"), {"kind": "EQUIPMENT"}).json()["results"][0]["name"], "Projector P-1")
        self.assertEqual(self.client.get(reverse("api_resources"), {"category": self.room_cat.pk}).json()["count"], 1)
        Resource.objects.filter(pk=self.room.pk).update(status="MAINTENANCE")
        self.assertEqual(self.client.get(reverse("api_resources"), {"available": "1"}).json()["count"], 1)

    def test_availability_checker(self):
        self.make_reservation(start=slot(1, 9, 11)[0], end=slot(1, 9, 11)[1], status="APPROVED")
        self.login(self.student)
        q = lambda s, e: self.client.get(reverse("api_availability"), {"resource": self.room.pk, "start": local_input(slot(1, s, e)[0]), "end": local_input(slot(1, s, e)[1])}).json()
        busy = q(10, 12)
        self.assertFalse(busy["ok"])
        self.assertEqual(len(busy["conflicts"]), 1)
        self.assertIsNotNone(busy["suggestion"])
        self.assertTrue(q(11, 12)["ok"])
        self.assertEqual(self.client.get(reverse("api_availability"), {"resource": "abc"}).status_code, 400)
        self.assertEqual(self.client.get(reverse("api_availability"), {"resource": 9999}).status_code, 404)

    def test_calendar_and_day_schedule(self):
        s, e = slot(1, 9, 11)
        self.make_reservation(start=s, end=e, status="APPROVED")
        self.login(self.student)
        day = timezone.localtime(s).date()
        cal = self.client.get(reverse("api_calendar"), {"resource": self.room.pk, "year": day.year, "month": day.month}).json()
        self.assertEqual(cal["days"][day.isoformat()]["count"], 1)
        self.assertEqual(self.client.get(reverse("api_calendar"), {"resource": self.room.pk, "year": 1900, "month": 13}).status_code, 400)
        sched = self.client.get(reverse("api_day_schedule"), {"resource": self.room.pk, "date": day.isoformat()}).json()
        self.assertEqual(sched["blocks"][0]["start"], 9.0)
        self.assertTrue(sched["blocks"][0]["mine"])
        self.assertNotIn("who", sched["blocks"][0])              # requesters never see other people's names
        self.login(self.admin)
        sched = self.client.get(reverse("api_day_schedule"), {"resource": self.room.pk, "date": day.isoformat()}).json()
        self.assertEqual(sched["blocks"][0]["who"], "Student Test")
        self.assertEqual(self.client.get(reverse("api_day_schedule"), {"resource": self.room.pk, "date": "bad"}).status_code, 400)

    def test_stats_endpoint(self):
        past = timezone.now() - timedelta(days=3)
        self.make_reservation(start=past, end=past + timedelta(hours=2), status="COMPLETED")
        self.login(self.admin)
        data = self.client.get(reverse("api_stats"), {"days": 7}).json()
        self.assertEqual(data["hours_by_resource"][0], {"name": "Room 101", "hours": 2.0})
        self.assertEqual(len(data["daily"]), 7)
        self.assertEqual(set(data["status_counts"]), {"PENDING", "APPROVED", "REJECTED", "CANCELLED", "COMPLETED"})

    def test_http_methods_are_restricted(self):
        self.login(self.student)
        self.assertEqual(self.client.post(reverse("api_resources")).status_code, 405)
        self.assertEqual(self.client.get(reverse("reservation_create")).status_code, 405)


# ---------------------------------------------------------------------------
class ExportTests(BaseTestCase):
    def test_csv_export_neutralises_formulas(self):
        res = self.make_reservation()
        Reservation.objects.filter(pk=res.pk).update(purpose="=HYPERLINK(\"http://evil\")")
        self.login(self.admin)
        resp = self.client.get(reverse("export_csv"), {"status": "PENDING"})
        self.assertEqual(resp.status_code, 200)
        self.assertIn("text/csv", resp["Content-Type"])
        text = resp.content.decode("utf-8-sig")
        self.assertIn("'=HYPERLINK", text)
        self.assertTrue(AuditLog.objects.filter(action="EXPORT_CSV").exists())

    def test_pdf_export(self):
        self.make_reservation(status="APPROVED")
        self.login(self.custodian)
        resp = self.client.get(reverse("export_pdf"), {"days": 30})
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.content.startswith(b"%PDF"))

    def test_export_requires_manager(self):
        self.login(self.faculty)
        self.assertEqual(self.client.get(reverse("export_pdf")).status_code, 403)


# ---------------------------------------------------------------------------
class PageRenderingTests(BaseTestCase):
    """Every page renders (no template errors) for the roles that may open it."""

    def setUp(self):
        super().setUp()
        self.make_reservation(); self.make_reservation(user=self.faculty, start=slot(2)[0], end=slot(2)[1], status="APPROVED")
        past = timezone.now() - timedelta(days=1)
        self.make_reservation(resource=self.projector, start=past, end=past + timedelta(hours=1), status="APPROVED")
        MaintenanceRequest.objects.create(resource=self.room, reported_by=self.student, title="Flickering light", description="The light flickers.")
        EquipmentConditionLog.objects.create(resource=self.projector, logged_by=self.custodian, condition="GOOD")

    def test_public_pages(self):
        for name in ("login", "register"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 200)

    def test_requester_pages(self):
        for user in (self.student, self.faculty):
            self.login(user)
            for url in (reverse("home"), reverse("resource_list"), reverse("resource_detail", args=[self.room.pk]),
                        reverse("resource_detail", args=[self.projector.pk]), reverse("my_reservations"),
                        reverse("my_reservations") + "?tab=past", reverse("my_reservations") + "?tab=pending", reverse("my_reservations") + "?tab=all",
                        reverse("maintenance_list")):
                self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_manager_pages(self):
        for user in (self.admin, self.custodian):
            self.login(user)
            for url in (reverse("manage_dashboard"), reverse("manage_reservations"), reverse("manage_reservations") + "?status=ALL",
                        reverse("manage_resources"), reverse("manage_conditions"), reverse("condition_create"),
                        reverse("manage_maintenance"), reverse("manage_maintenance") + "?status=OPEN", reverse("manage_reports"),
                        reverse("resource_detail", args=[self.room.pk])):
                self.assertEqual(self.client.get(url).status_code, 200, url)
        self.login(self.admin)
        for url in (reverse("manage_audit"), reverse("resource_create"), reverse("resource_edit", args=[self.room.pk])):
            self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_404_page(self):
        self.login(self.student)
        self.assertEqual(self.client.get("/resources/99999/").status_code, 404)
        self.assertEqual(self.client.get("/no/such/page/").status_code, 404)

    def test_navigation_matches_role(self):
        self.login(self.student)
        body = self.client.get(reverse("home")).content.decode()
        self.assertIn("My reservations", body); self.assertNotIn("Audit log", body)
        self.login(self.admin)
        body = self.client.get(reverse("manage_dashboard")).content.decode()
        self.assertIn("Audit log", body)
        self.login(self.custodian)
        self.assertNotIn("Audit log", self.client.get(reverse("manage_dashboard")).content.decode())


class SeedCommandTests(TestCase):
    def test_seed_demo_creates_valid_non_overlapping_data(self):
        call_command("seed_demo", verbosity=0, stdout=open(os.devnull, "w"))
        self.assertGreater(Reservation.objects.count(), 50)
        self.assertTrue(User.objects.filter(username="student1").exists())
        active = list(Reservation.objects.active().order_by("resource_id", "start_time"))
        for a, b in zip(active, active[1:]):
            if a.resource_id == b.resource_id:
                self.assertLessEqual(a.end_time, b.start_time)
        call_command("seed_demo", verbosity=0)             # idempotent


@unittest.skipIf(connection.vendor == "sqlite", "needs a database with real row locking (PostgreSQL / MySQL)")
class ConcurrentBookingTests(TransactionTestCase):
    """Eight people press 'Send request' for the same slot at the same moment: exactly one wins."""

    def test_only_one_of_many_simultaneous_requests_succeeds(self):
        building = Building.objects.create(name="B", code="B1")
        cat = ResourceCategory.objects.create(name="Room", kind="ROOM")
        room = Resource.objects.create(name="Race Room", category=cat, building=building, capacity=10)
        users = [User.objects.create_user(username=f"u{i}", email=f"u{i}@x.test", password=PASSWORD) for i in range(8)]
        start, end = slot(1, 9, 10)
        results, barrier = [], threading.Barrier(len(users))

        def worker(user):
            try:
                barrier.wait()
                services.create_reservation(requester=user, resource=room, start=start, end=end, purpose="Race for the room")
                results.append("ok")
            except services.BookingError:
                results.append("conflict")
            finally:
                connections.close_all()

        threads = [threading.Thread(target=worker, args=(u,)) for u in users]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(results.count("ok"), 1, results)
        self.assertEqual(results.count("conflict"), 7, results)
        self.assertEqual(Reservation.objects.count(), 1)
