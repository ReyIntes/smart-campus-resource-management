# Smart Campus Resource and Facility Management System

ICT 07 Senior Project, **Option A**. One platform for room reservations, laboratory equipment checkouts and facility maintenance requests.

- **Role 1 (Student / Faculty):** browse rooms and equipment, use an interactive calendar and a live availability checker, request reservations without a page reload, and watch the approval status update on its own.
- **Role 2 (Facility Admin / Custodian):** approve or reject in a modal dialog, log equipment condition after use, handle maintenance, and read utilization charts (Chart.js).
- **Core technical highlight:** double bookings are blocked by three layers: a table `CHECK`, a locked ORM overlap query inside a transaction, and (on PostgreSQL) an `EXCLUDE USING gist` constraint.

| Layer | Technology |
|---|---|
| Backend | Python 3.10+, Django 4.2 LTS (works with 5.1) |
| Database | PostgreSQL (recommended) or MySQL. SQLite is only for a quick local trial |
| Frontend | HTML5, Bootstrap 5.3, custom CSS variables, vanilla JavaScript ES6+, Fetch API, Chart.js 4 |
| Reports | ReportLab (PDF), `csv` module (CSV) |
| Config | python-dotenv (`.env`) |

Bootstrap, Chart.js and the font are **bundled in `static/vendor/`**, so the app works offline and without a CDN.

---

## 1. Project structure

```
project-root/
├── backend/
│   ├── manage.py
│   ├── config/                 settings, urls, wsgi/asgi
│   └── app/
│       ├── models.py           3NF schema
│       ├── services.py         booking rules, overlap check, review, maintenance logic
│       ├── middleware.py       RBAC, rate limiting, audit logging
│       ├── views.py            HTML pages
│       ├── api.py              JSON endpoints used by fetch()
│       ├── exports.py          CSV and PDF reports
│       ├── forms.py            server-side validation
│       ├── migrations/         0001 schema, 0002 PostgreSQL exclusion constraint
│       ├── management/commands/seed_demo.py, export_seed_sql.py
│       └── tests.py            68 automated tests
├── static/
│   ├── css/app.css             custom styling over Bootstrap
│   ├── js/                     app.js (shared), forms.js, booking.js, ... (fetch + DOM)
│   └── vendor/                 bootstrap, chartjs, fonts
├── templates/                  Django templates (base, registration, resources, manage, ...)
├── docs/                       ERD.md, erd.png, erd.svg, SRS.md, API.md
├── .env.example
├── .gitignore
├── database_seed.sql
├── requirements.txt
└── README.md
```

---

## 2. Quick start (about 5 minutes)

You need **Python 3.10 or newer** and **Git**. Run the commands from the project root.

### Windows (PowerShell)
```powershell
python -m venv venv
venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
```
If PowerShell blocks the activate script, run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once, or use Command Prompt and `venv\Scripts\activate.bat`.

### macOS / Linux
```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

### Then, on every system
1. Open `.env` and set a real `SECRET_KEY`. Generate one with:
   ```bash
   python -c "from django.core.management.utils import get_random_secret_key as g; print(g())"
   ```
2. Build the database and add sample data:
   ```bash
   cd backend
   python manage.py migrate
   python manage.py seed_demo
   python manage.py runserver
   ```
3. Open <http://127.0.0.1:8000/> and sign in with one of the accounts below.

The default `.env.example` uses SQLite so the first run needs nothing else. **Switch to PostgreSQL or MySQL (section 3) before your defense**, because those are the approved databases.

### Demo accounts
Password for every demo account: `Campus@2026!`

| Username | Role | What to try |
|---|---|---|
| `student1`, `student2`, `student3` | Student | Book a room, watch a status change |
| `faculty1`, `faculty2` | Faculty | Same as students |
| `custodian1` | Custodian | Approve requests, log conditions, maintenance |
| `facility.admin` | Facility admin | Everything, plus resources and the audit log |

For the Django admin site (`/django-admin/`) create a superuser: `python manage.py createsuperuser`.
Change or delete these demo accounts before putting the system on a real server.

---

## 3. Using PostgreSQL or MySQL

### PostgreSQL (recommended)
```sql
CREATE USER smart_campus_user WITH PASSWORD 'choose-a-strong-password';
CREATE DATABASE smart_campus OWNER smart_campus_user;
```
In `.env`:
```
DB_ENGINE=postgresql
DB_NAME=smart_campus
DB_USER=smart_campus_user
DB_PASSWORD=choose-a-strong-password
DB_HOST=127.0.0.1
DB_PORT=5432
```
Then `python manage.py migrate` and `python manage.py seed_demo`. Migration `0002` also installs the exclusion constraint that makes the database itself refuse overlapping bookings (it enables the `btree_gist` extension; PostgreSQL 13+ allows the database owner to do that. If your server does not, the migration prints a notice and the application-level protection still works).

### MySQL / MariaDB
```sql
CREATE DATABASE smart_campus CHARACTER SET utf8mb4;
CREATE USER 'smart_campus_user'@'localhost' IDENTIFIED BY 'choose-a-strong-password';
GRANT ALL PRIVILEGES ON smart_campus.* TO 'smart_campus_user'@'localhost';
```
In `.env`: `DB_ENGINE=mysql`, `DB_PORT=3306` and the same name, user and password. The pure-Python `PyMySQL` driver in `requirements.txt` is used automatically, so no C compiler is needed on Windows.

### Seeding with SQL instead of the command
`database_seed.sql` contains departments, buildings, categories, 16 resources and the demo users (with PBKDF2 password hashes). After `migrate`, on an **empty** database:
```bash
psql -U smart_campus_user -d smart_campus -f database_seed.sql      # PostgreSQL
mysql -u smart_campus_user -p smart_campus < database_seed.sql       # MySQL
```
It has no reservations (those depend on today's date). Run `python manage.py seed_demo` afterwards if you want sample bookings and charts. Regenerate the file any time with `python manage.py export_seed_sql > ../database_seed.sql`.

---

## 4. Running the tests

```bash
cd backend
python manage.py test app -v 2
```
68 tests cover access control, overlap prevention, validation, CSRF, XSS escaping, password hashing, rate limiting, audit logging, every JSON endpoint, CSV/PDF exports and rendering of every page. One test starts 8 threads that book the same slot at once and checks exactly one wins (runs on PostgreSQL/MySQL, skipped on SQLite).

---

## 5. Who can do what

| Area | Anonymous | Student / Faculty | Custodian | Facility admin |
|---|---|---|---|---|
| Sign in, register | yes | | | |
| Browse resources, calendar, availability | redirect to login | yes | yes | yes |
| Request / cancel own reservations, report problems | redirect | yes | **403** | **403** |
| Approve / reject, condition logs, maintenance, charts, exports | redirect | **403** | yes | yes |
| Add / edit / delete resources | redirect | **403** | **403** | yes |
| Audit log | redirect | **403** | **403** | yes |

This is enforced twice: by `RoleBasedAccessMiddleware` (URL rules) and again by view decorators.

---

## 6. API overview

Full details, request and response examples are in [`docs/API.md`](docs/API.md).

| Method | URL | Used for |
|---|---|---|
| GET | `/api/resources/` | live search and filters |
| GET | `/api/availability/` | AJAX slot checker |
| GET | `/api/calendar/`, `/api/day-schedule/` | interactive calendar and schedule strip |
| POST | `/reservations/create/` | asynchronous reservation request |
| GET | `/api/my-reservations/` | live status polling |
| POST | `/api/reservations/<id>/cancel/` | inline cancel |
| POST | `/api/manage/reservations/<id>/review/` | approve / reject from the modal |
| POST | `/api/manage/resources/<id>/status/` | pause or reopen bookings |
| POST/DELETE | `/api/manage/resources/<id>/delete/` | inline delete (admin) |
| POST | `/api/manage/maintenance/<id>/status/` | maintenance status buttons |
| GET | `/api/manage/stats/` | data for Chart.js |

---

## 7. Security controls

| Threat | Control | Where |
|---|---|---|
| Plain-text passwords | PBKDF2-SHA256, per-user salt, 600k+ iterations; password validators | `settings.PASSWORD_HASHERS`, `AUTH_PASSWORD_VALIDATORS` |
| SQL injection | Django ORM only, no string-built SQL. Search input is passed as parameters | all of `app/` |
| XSS | Template auto-escaping; `textContent` / `setAttribute` for every JS insertion; no `innerHTML` with data; PDF text escaped | `templates/`, `static/js/` |
| CSRF | `CsrfViewMiddleware`, `{% csrf_token %}` in forms, `X-CSRFToken` header on every fetch write | `static/js/app.js` |
| Broken access control | Custom RBAC middleware (302 / 403) plus view decorators; users can only cancel their own reservations | `app/middleware.py`, `app/decorators.py` |
| Role tampering | Registration form accepts only Student or Faculty | `forms.RegisterForm.clean_role` |
| Brute force and floods | `RateLimitMiddleware` (per user or IP) and a failed-login lock | `app/middleware.py` |
| No traceability | `AuditLogMiddleware` records IP, time, action, result for admin writes, sign-ins, denials, throttling | `app/models.AuditLog` |
| Secrets in Git | `.env` ignored; `.env.example` has placeholders; the app refuses to start in production without a `SECRET_KEY` | `.gitignore`, `settings.py` |
| Clickjacking, sniffing | `X-Frame-Options: DENY`, `nosniff`, same-origin referrer policy; secure cookies, HSTS and SSL redirect when `DEBUG=False` | `settings.py` |
| Open redirect | Django's `next` host check on sign-in | `LoginView` |
| CSV formula injection | Cells starting with `=`, `+`, `-`, `@` are prefixed with `'` | `app/exports.py` |
| Double booking races | Row locks, transaction, DB constraints | `app/services.py`, migration 0002 |
| Logout CSRF | Sign out accepts POST only | `views.SignOutView` |

`X-Forwarded-For` is deliberately **not** trusted for the audit IP, because clients can fake it. Behind a reverse proxy, configure the proxy to set `REMOTE_ADDR` correctly.

---

## 8. Requirement checklist (from the course specification)

| Requirement | Done in |
|---|---|
| 3NF schema, explicit PKs, FKs, indexes | `models.py`, `docs/ERD.md` |
| ORM only | whole project |
| Custom RBAC middleware, redirect and 403 | `middleware.py` |
| `.env` isolation, excluded from Git | `.env.example`, `.gitignore` |
| Bootstrap 5 responsive grid | all templates; navbar and filters collapse into offcanvas drawers |
| Bootstrap Modals, Toasts, Offcanvas, Cards | review/cancel/delete modals, toast region, nav drawer and filter drawer, resource cards |
| Custom CSS variables | `static/css/app.css` (`:root` tokens) |
| At least 3 fetch() features | live search, slot checker, async reservation submit, approve/reject modal, inline cancel, status toggle, inline delete, maintenance buttons, status polling (9 total) |
| Dual-layer validation | `static/js/forms.js`, `booking.js` plus `forms.py`, `services.py` |
| Chart.js from JSON | `static/js/manage_dashboard.js` + `/api/manage/stats/` (3 charts) |
| CSRF, XSS, password hashing | section 7 |
| Interactive JS calendar | `static/js/booking.js` (custom, no library) |
| Overlap prevention with DB constraints and ORM | `services.py`, migration 0002 |
| **Extra credit 1:** PDF / CSV reporting | `exports.py`, `/manage/reports/` |
| **Extra credit 2:** rate limiting and audit logging middleware | `middleware.py`, `/manage/audit/` |
| Repository structure | this tree |

---

## 9. Git workflow

Keep the history clean and readable: small commits with a clear message, one purpose each (`feat:`, `fix:`, `docs:`, `test:`, `chore:`).

First push to your empty GitHub repository (change the URL to yours):
```bash
git init
git branch -M main
git add .
git status            # check that .env, venv/ and db.sqlite3 are NOT listed
git commit -m "chore: initial project structure and Django configuration"
git remote add origin https://github.com/ReyIntes/smart-campus-resource-management.git
git push -u origin main
```
`git status` must not show `.env`. If it ever was committed, rotate the secrets: removing the file is not enough because it stays in history.

Suggested branches for a team of three: `feature/booking`, `feature/manager-dashboard`, `feature/security`, merged into `main` through pull requests.

---

## 10. Defense cheat sheet

1. **How do you stop double booking?** Three layers: `CHECK`, locked ORM overlap query, PostgreSQL `EXCLUDE` constraint. Show `test_only_one_of_many_simultaneous_requests_succeeds`.
2. **Why are the active statuses PENDING and APPROVED?** A pending request holds the slot so two people are not told "free" for the same time. Rejecting or cancelling frees it.
3. **Show RBAC.** Sign in as a student and open `/manage/dashboard/`: 403. Open `/` signed out: redirect.
4. **Show CSRF.** Remove the `X-CSRFToken` header in DevTools and repeat a request: 403.
5. **Show XSS safety.** Book with the purpose `<script>alert(1)</script>`; it appears as text.
6. **Show the audit log.** Approve a request, then open `/manage/audit/` as facility admin.
7. **Why services.py?** Business rules live in one place so forms, the API and commands cannot disagree.

---

## 11. Troubleshooting

| Problem | Fix |
|---|---|
| `ImproperlyConfigured: SECRET_KEY is missing` | You did not copy `.env.example` to `.env`, or left `SECRET_KEY=change-me...`. Set a real key |
| `could not connect to server` | PostgreSQL is not running, or `DB_*` values in `.env` are wrong |
| `ModuleNotFoundError` | The virtual environment is not active. Re-run the activate command, then `pip install -r requirements.txt` |
| Page looks unstyled | Run the server from `backend/` and use `DEBUG=True`; static files are served from `static/` |
| `CSRF verification failed` | Clear cookies for the site, or make sure you open it as `127.0.0.1` consistently |
| Port already in use | `python manage.py runserver 8001` |
| `btree_gist` notice during migrate | Harmless. See section 3. Ask a database admin to run `CREATE EXTENSION btree_gist;` once, then re-run migrate on a fresh database |

---

## 12. Not included

Real-time push (SSE/WebSockets) was not built. Status changes reach the requester by polling every 15 seconds, which is enough for the "live status" requirement. Email notifications are out of scope.
