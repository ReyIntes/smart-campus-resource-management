# Software Requirements Specification

**Project:** Smart Campus Resource and Facility Management System (ICT 07, Option A)
**Stack:** Python 3 / Django 4.2+, PostgreSQL (or MySQL), Bootstrap 5, vanilla JavaScript (ES6+, Fetch), Chart.js

## 1. Purpose and scope

The system lets a university manage room reservations, laboratory equipment checkouts and facility maintenance requests in one place. Students and faculty find a free slot and ask for it. Facility admins and custodians review requests, record the condition of equipment after use, handle maintenance, and watch utilization.

Out of scope: payments, hardware access control, email delivery, mobile native apps.

## 2. Users and roles

| Role | Group | Can do |
|---|---|---|
| Student | Role 1 | Browse resources, use the calendar and availability checker, request reservations, cancel own upcoming requests, watch statuses update live, report problems |
| Faculty | Role 1 | Same as student |
| Custodian | Role 2 | Approve or reject requests, log equipment condition, pause or reopen resources, work maintenance requests, view charts, export reports |
| Facility admin | Role 2 | Everything a custodian can do, plus add, edit and delete resources, and read the audit log |

Self-registration creates only Student or Faculty accounts. Role 2 accounts are created by an administrator.

## 3. Functional requirements

### Authentication and access control
- **FR-01** Users sign in with username and password; sessions expire after 8 hours.
- **FR-02** Students and faculty can register; the role cannot be tampered with to become a manager.
- **FR-03** Anonymous requests to any protected URL are redirected to the sign-in page (HTTP 302).
- **FR-04** A signed-in user without the required role receives HTTP 403 (HTML page for browsers, JSON for the API).
- **FR-05** Repeated failed sign-ins from one IP are blocked temporarily (HTTP 429).

### Role 1: requesters
- **FR-10** Browse and filter resources by text, kind, type, building and availability without a page reload.
- **FR-11** View an interactive month calendar per resource showing how busy each day is.
- **FR-12** View a day schedule strip showing booked and pending slots.
- **FR-13** An availability checker tells, as the user types, whether the chosen slot is free, why not, and suggests the next free slot.
- **FR-14** Submit a reservation asynchronously; field errors appear next to the inputs.
- **FR-15** See each request's status (pending, approved, rejected, cancelled, completed) update automatically within 15 seconds.
- **FR-16** Cancel an upcoming pending or approved reservation in place.
- **FR-17** Report a maintenance problem for any resource.

### Role 2: managers
- **FR-20** Review pending requests in a modal dialog; approving checks conflicts again, rejecting requires a reason.
- **FR-21** Log the condition of a resource after use; damage opens a high-priority maintenance request and pauses the resource.
- **FR-22** Dashboard with interactive Chart.js charts (hours used per resource, requests by status, requests per day) loaded from a JSON endpoint, with a selectable period.
- **FR-23** Pause or reopen a resource's bookings with one click.
- **FR-24** Move maintenance requests between open, in progress and resolved; resolving the last open request reopens the resource.
- **FR-25** Facility admin: create, edit and delete resources (deletion is refused when reservation history exists).
- **FR-26** Export reservations as CSV and a utilization summary as PDF.
- **FR-27** Facility admin: read a searchable audit log.

### Booking rules
- **FR-30** No two active (pending or approved) reservations for the same resource may overlap in time.
- **FR-31** Bookings must be in the future, within 07:00 to 21:00, on a single day, between 15 minutes and 8 hours, at most 120 days ahead.
- **FR-32** Room bookings cannot exceed the room capacity.
- **FR-33** Resources under maintenance or retired cannot be booked.

## 4. Non-functional requirements

| ID | Requirement | How it is met |
|---|---|---|
| NFR-01 | Normalized schema | 3NF, see [ERD.md](ERD.md) |
| NFR-02 | No raw SQL string building | Django ORM everywhere; the only hand-written SQL is a constant statement in migration 0002 |
| NFR-03 | Passwords | PBKDF2-SHA256 with per-user salt (Django default), validators for length, commonness and similarity |
| NFR-04 | CSRF | Django middleware; every fetch sends `X-CSRFToken`; forms contain `{% csrf_token %}` |
| NFR-05 | XSS | Template auto-escaping; JavaScript inserts server data with `textContent` and `setAttribute` only; CSV cells starting with `=`, `+`, `-`, `@` are neutralised |
| NFR-06 | Secrets | `.env` file, excluded by `.gitignore`; `.env.example` has placeholders only |
| NFR-07 | Responsive | Bootstrap 5 grid designed for 1200px+, 768px and 375px; tables scroll inside `.table-responsive`; navigation collapses into an offcanvas drawer |
| NFR-08 | Accessibility | Skip link, visible focus ring, labelled controls, `aria-live` regions, text alternatives to charts, reduced-motion support |
| NFR-09 | Concurrency | Row locking plus a database exclusion constraint; verified by an 8-thread race test |
| NFR-10 | Auditability | Sign-ins, denials, throttling and every admin write recorded with IP, time and action |

## 5. Constraints
Team of up to 3. Django 4.2+, PostgreSQL or MySQL, Bootstrap 5, vanilla ES6+ JavaScript, Chart.js. Repository layout is fixed by the course specification.

## 6. Main use cases

**UC-1 Book a room.** The student opens a room, picks a day on the calendar, sets start and end, sees "This slot is free", enters a purpose and presses Send request. The request appears as pending.
**UC-2 Review a request.** The facility admin opens Requests, presses Approve, optionally adds a note and confirms. The student's status badge changes to approved without a refresh.
**UC-3 Return equipment.** After a booking ends, the custodian logs the condition. If it is damaged, the equipment is paused and a maintenance request appears.
**UC-4 Read utilization.** The admin opens the dashboard, switches the period to 90 days and downloads the PDF summary.

## 7. Acceptance
All items in section 3 have automated tests in `backend/app/tests.py` (`python manage.py test app`).
