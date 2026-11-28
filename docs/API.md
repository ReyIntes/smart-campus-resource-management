# API Specification

All endpoints live in the same Django project and use the signed-in session cookie. They return JSON, validate every input on the server and never trust the browser.

**Conventions**

- Authentication: session cookie. An anonymous call is **redirected (302)** to `/login/`. The front-end helper `SC.api()` detects this and sends the browser to the sign-in page.
- Authorization: a wrong role returns **403** with `{"error": "..."}`.
- CSRF: every `POST`/`DELETE` must send the header `X-CSRFToken: <token>` (the token is in `<meta name="csrf-token">`). Without it Django answers **403**.
- Errors: `{"ok": false, "error": "human readable message", "errors": {"field": ["..."]}}`. Conflicts use **409**, validation problems **400**, rate limiting **429** with a `Retry-After` header.
- Times are exchanged as local `YYYY-MM-DDTHH:MM` strings (campus time zone from `TIME_ZONE`).

## Public pages

| Method | URL | Purpose |
|---|---|---|
| GET, POST | `/login/` | Sign in (throttled after repeated failures) |
| POST | `/logout/` | Sign out (POST only) |
| GET, POST | `/register/` | Student or faculty registration |

## Browsing (any signed-in user)

### `GET /api/resources/`
Live search for the catalogue.

| Query | Meaning |
|---|---|
| `q` | text matched against name, description, building, type (max 80 chars) |
| `kind` | `ROOM` or `EQUIPMENT` |
| `category`, `building` | numeric ids |
| `available=1` | only resources that can be booked |

```json
{"ok": true, "count": 1, "results": [
  {"id": 3, "name": "Computer Lab A", "category": "Computer Laboratory", "kind": "ROOM",
   "building": "Engineering Building", "location": "Room 305", "capacity": 40,
   "status": "AVAILABLE", "status_label": "Available", "description": "40 workstations...", "url": "/resources/3/"}]}
```

### `GET /api/availability/?resource=3&start=2026-12-01T09:00&end=2026-12-01T11:00&attendees=5`
The AJAX slot checker.

```json
{"ok": false,
 "messages": ["That time overlaps an existing reservation."],
 "conflicts": [{"time": "10:00 AM - 12:00 PM", "status": "APPROVED", "status_label": "Approved"}],
 "suggestion": {"start": "2026-12-01T12:00", "end": "2026-12-01T14:00", "label": "12:00 PM - 2:00 PM"}}
```
`ok` is `true` only when every booking rule passes and nothing overlaps. `suggestion` is the next free slot of the same length that day, or `null`.

### `GET /api/calendar/?resource=3&year=2026&month=12`
Month data for the interactive calendar. `days` maps `YYYY-MM-DD` to `{count, hours}` of active reservations.

### `GET /api/day-schedule/?resource=3&date=2026-12-01`
Blocks for the schedule strip: `{start, end}` as decimal hours, `status`, `time`, `mine`. Requester sees no other person's name; managers also get `who`.

## Requester endpoints (Role 1 only, others get 403)

### `POST /reservations/create/`
Form-encoded (`FormData`). Works with fetch (send header `X-Requested-With: XMLHttpRequest`) and as a normal form post.

| Field | Rule |
|---|---|
| `resource` | existing resource id |
| `start_time`, `end_time` | `YYYY-MM-DDTHH:MM`; future; same day; 07:00 to 21:00; 15 min to 8 h; at most 120 days ahead |
| `purpose` | 5 to 255 characters |
| `attendees` | 1 or more; at most the room capacity |

Responses: **201** `{"ok": true, "message": "...", "reservation": {...}}`, **400** field errors, **409** slot taken.

### `GET /api/my-reservations/`
The caller's latest 100 reservations. Polled every 15 seconds to refresh status badges.

### `POST /api/reservations/<id>/cancel/`
Cancels an upcoming pending or approved reservation owned by the caller. **403** if it belongs to someone else, **409** if it can no longer be cancelled.

## Manager endpoints (Facility admin and custodian)

### `POST /api/manage/reservations/<id>/review/`
```json
{"action": "approve", "remarks": "Enjoy the session"}
{"action": "reject",  "remarks": "Room is closed for exams"}
```
Reject needs `remarks` of 5 or more characters. Approve re-checks overlaps against approved bookings. **409** if the request was already reviewed. Response includes the updated `reservation` and `pending_count`.

### `POST /api/manage/resources/<id>/status/`
`{"status": "AVAILABLE" | "MAINTENANCE"}`. Retired resources cannot be toggled (409).

### `POST /api/manage/maintenance/<id>/status/`
`{"status": "OPEN" | "IN_PROGRESS" | "RESOLVED"}`. Starting work assigns the caller and pauses the resource; resolving the last open request reopens it.

### `GET /api/manage/stats/?days=30`
Feeds Chart.js.

```json
{"ok": true, "days": 30, "total_hours": 334.0,
 "hours_by_resource": [{"name": "Computer Lab A", "hours": 62.0}],
 "status_counts": {"PENDING": 4, "APPROVED": 20, "REJECTED": 5, "CANCELLED": 3, "COMPLETED": 40},
 "daily": [{"date": "2026-11-01", "count": 3}]}
```

### Reports
| Method | URL | Notes |
|---|---|---|
| GET | `/manage/reports/reservations.csv?status=&date_from=&date_to=` | UTF-8 CSV with BOM for Excel; formula-looking cells are neutralised |
| GET | `/manage/reports/utilization.pdf?days=30` | PDF generated with ReportLab |

## Facility admin only

| Method | URL | Purpose |
|---|---|---|
| POST, DELETE | `/api/manage/resources/<id>/delete/` | Delete a resource. **409** when reservation history exists |
| GET, POST | `/manage/resources/new/`, `/manage/resources/<id>/edit/` | Resource forms |
| GET | `/manage/audit/` | Audit log (filter by action, user, IP) |

## Status codes at a glance

| Code | Meaning |
|---|---|
| 200 / 201 | Success / created |
| 302 | Not signed in, redirected to `/login/` |
| 400 | Validation failed |
| 403 | Wrong role or missing CSRF token |
| 404 | Not found |
| 405 | Wrong HTTP method |
| 409 | Conflict (slot taken, already reviewed, has history) |
| 429 | Rate limited |
