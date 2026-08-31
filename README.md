# GraminStock

A hyperlocal grocery and general-store delivery platform connecting rural
and semi-urban customers with nearby local shops (kirana stores). A
customer browses what's actually in stock at shops near them, orders for
delivery or self-pickup, and tracks the order; a shopkeeper manages their
own catalogue, stock, offers, and orders, with an admin curating the
shared product catalogue and approving new shops before they go live.

## Project purpose and agreed scope

The agreed scope is a single Django project serving three kinds of users
against one shared database:

- **Customers** — browse nearby shops and products, order for delivery or
  pickup, and manage their own addresses, cart, and order history.
- **Shopkeepers** — list their own products against a shared catalogue,
  manage stock/offers/orders, and record in-person ("offline") sales
  alongside online orders.
- **Administrators** — curate the shared product catalogue and the
  geography reference data (see below), and approve new shopkeeper
  accounts.

One account can hold both a customer and a shopkeeper profile at once
(see `apps/users`) — there is no separate "business account" concept.
Location is modelled as a fixed India-specific hierarchy (Country → State
→ District → Mandal → Panchayat → Village, see `apps/geography`) rather
than free-text addresses, so a shop's location resolves consistently
regardless of how the address was typed.

## Supported features

**Customer-facing**
- Mobile-number signup/login, with OTP-based (email) password reset.
- Browse by category or nearby shops, either as a list or on a map
  (distance-sorted, live search-as-you-type suggestions).
- Cart, checkout (delivery or self-pickup), order history, and
  cancellation.
- Multiple saved delivery addresses, current-location detection.
- Shop offers/deals, "notify me" for out-of-stock products.
- In-app notifications (order status changes, offers, back-in-stock).
- A single account can also hold a shopkeeper profile (see above) and
  switch between the two without a separate login.

**Shopkeeper-facing** (gated on admin approval)
- Manage the shop's own product listings (price, stock, availability)
  against the shared catalogue, plus shop-specific offers.
- Manage incoming online orders through a status workflow (placed →
  confirmed → packed/out for delivery → delivered, or cancelled), with
  automatic stock restocking on cancellation.
- Record walk-in ("offline") sales and view a combined online+offline
  sales report.
- Low-stock/out-of-stock notifications, shop profile and hours
  management (delivery radius, pickup availability).

**Administrative**
- Curate the shared product catalogue and categories (Django admin).
- Approve/deactivate shopkeeper accounts.
- Maintain the geography reference hierarchy.

**Platform-wide**
- Four supported languages (see below).
- Secure OTP generation/storage and rate-limiting for password resets.

## Python and Django versions

- **Python 3.12 or newer** — developed and tested on 3.13.4.
- **Django 6.1** (pinned `>=6.1,<6.2` in `requirements.txt`).

## Virtual environment

From the project root (`graminstock/`, the folder containing `manage.py`):

**Windows (PowerShell)**
```powershell
python -m venv venv
venv\Scripts\Activate.ps1
```

**macOS / Linux**
```bash
python3 -m venv venv
source venv/bin/activate
```

## Dependency installation

With the virtual environment active:

```bash
pip install -r requirements.txt
```

This installs Django, `psycopg2-binary` (PostgreSQL driver), Pillow
(image handling for product/shop photos), and `python-dotenv`
(`.env` loading).

## PostgreSQL database creation

Requires a running PostgreSQL server (locally installed, or a container).
Create an empty database and a user that can access it — for example,
using `psql`:

```sql
CREATE DATABASE graminstock;
CREATE USER graminstock_user WITH PASSWORD 'choose-a-strong-password';
GRANT ALL PRIVILEGES ON DATABASE graminstock TO graminstock_user;
```

(Using the default `postgres` superuser role for local development, as
`.env.example` does, also works — just make sure `DB_USER`/`DB_PASSWORD`
in `.env` match whatever role you actually created.)

Django creates all tables via migrations (see below) — there's no schema
to load by hand. `database_schema/` holds a non-authoritative reference
snapshot (ERD + `pg_dump` output) of that schema for browsing without a
running database; see `database_schema/README.md` for how it's kept in
sync.

## Environment variables

Copy the example file and fill in real values:

```bash
cp .env.example .env
```

**Never commit `.env`.** Variables it defines:

| Variable | Purpose | Default if unset |
|---|---|---|
| `DJANGO_SECRET_KEY` | Django's cryptographic signing key. | *(required — startup fails without it)* |
| `DJANGO_DEBUG` | `True`/`False`. Only ever `True` for local dev. | `False` |
| `DJANGO_ALLOWED_HOSTS` | Comma-separated hostnames the app will serve. | `127.0.0.1,localhost` |
| `ICONS_DIR` | Folder holding app icons (logo, category images) — kept separate from `static/` so it can be relocated without touching templates. | `<project root>/icons` |
| `DB_NAME` | PostgreSQL database name. | `graminstock` |
| `DB_USER` | PostgreSQL role name. | *(required)* |
| `DB_PASSWORD` | PostgreSQL role password. | *(required)* |
| `DB_HOST` | Database host. | `localhost` |
| `DB_PORT` | Database port. | `5432` |
| `EMAIL_BACKEND` | Django email backend (see below). | `django.core.mail.backends.smtp.EmailBackend` |
| `EMAIL_HOST` | SMTP server. | `smtp.gmail.com` |
| `EMAIL_PORT` | SMTP port. | `587` |
| `EMAIL_USE_TLS` | `True`/`False`. | `True` |
| `EMAIL_HOST_USER` | SMTP account username (the sending address). | *(required to actually send mail)* |
| `EMAIL_HOST_PASSWORD` | SMTP account password / app password. | *(required to actually send mail)* |
| `DEFAULT_FROM_EMAIL` | "From" address on outgoing mail. | falls back to `EMAIL_HOST_USER` |

The following only matter under `config.settings.production` (see
**Deployment notes** below) — local development never reads them:

| Variable | Purpose | Default if unset |
|---|---|---|
| `DJANGO_CSRF_TRUSTED_ORIGINS` | Comma-separated full origins (with scheme, e.g. `https://example.com`) allowed to POST. | *(required in production)* |
| `DJANGO_SECURE_SSL_REDIRECT` | Redirect HTTP → HTTPS. Disable only if a proxy already does this. | `True` |
| `DJANGO_BEHIND_PROXY` | Trust `X-Forwarded-Proto` from a reverse proxy. Only set `True` if actually behind one. | `False` |
| `DJANGO_SECURE_HSTS_SECONDS` | HSTS max-age. **Leave at `0` until HTTPS is confirmed working** — see the warning below. | `0` |
| `DJANGO_SECURE_HSTS_INCLUDE_SUBDOMAINS` | Extend HSTS to subdomains. | `False` |
| `DJANGO_SECURE_HSTS_PRELOAD` | Mark eligible for browser HSTS preload lists. | `False` |
| `DB_SSL_REQUIRE` | Require TLS on the PostgreSQL connection. | `True` |

## Migrations

Every app's schema (including the geography and product-category seed
data) is applied through Django's normal migration system — there is no
separate seed script to run:

```bash
python manage.py migrate
```

Run `python manage.py makemigrations --check --dry-run` after changing
any model to confirm no migration is missing before committing.

## Superuser creation

```bash
python manage.py createsuperuser
```

Login uses **mobile number**, not username/email (`apps.users.User`'s
`USERNAME_FIELD`) — enter a mobile number and password when prompted.
The Django admin is then available at `/admin/`.

## Development server

```bash
python manage.py runserver
```

Serves at `http://127.0.0.1:8000/` by default. This is a development
server only — see **Deployment notes** below for production.

## Running tests

```bash
python manage.py test
```

Runs the full suite across every app. To run one app's tests (faster
while iterating):

```bash
python manage.py test apps.accounts
```

Add `--keepdb` to skip rebuilding the test database between runs (the
test suite creates and drops its own `test_<DB_NAME>` database each time
otherwise).

## Static and media configuration

- **Static files** (CSS, JS, and app icons under `static/`) are served
  from `STATIC_URL = 'static/'`. `STATICFILES_DIRS` includes the
  project's own `static/` folder plus `ICONS_DIR` (see Environment
  variables) mounted at `static/images/`. Run
  `python manage.py collectstatic` to gather everything into
  `STATIC_ROOT` (`staticfiles/`) before deploying — in `DEBUG=True`
  development, Django serves static files directly with no separate
  step needed.
- **Media files** (uploaded shop/product photos) are served from
  `MEDIA_URL = 'media/'`, stored under `MEDIA_ROOT` (`media/`). In
  production, media should be served by the web server or an object
  store, not by Django itself (see Deployment notes).

## Email / OTP configuration

Password resets (both customer and shopkeeper) are OTP-based, sent by
email — there is no username/security-question fallback. The OTP itself
is generated with Python's `secrets` module (not `random`) and only a
keyed hash of it is ever stored (`apps.users.models.OtpAttempt` /
`User.reset_otp_hash`); a submitted code is checked against that hash,
never compared to a stored plaintext value. Issuing and verifying OTPs
is rate-limited per account **and** per IP address, enforced from the
database rather than the session.

By default this uses Django's SMTP backend against Gmail
(`EMAIL_HOST=smtp.gmail.com`), authenticated with an
[app password](https://myaccount.google.com/apppasswords) (not your
regular Gmail password) in `EMAIL_HOST_PASSWORD`. For local development
without sending real email, set in `.env`:

```
EMAIL_BACKEND=django.core.mail.backends.console.EmailBackend
```

which prints outgoing mail (including the OTP) to the console instead of
sending it.

## Supported languages

Four languages, selectable in-app and stored per session:

- English (`en`) — the source language; no translation catalogue needed.
- Hindi (`hi`)
- Tamil (`ta`)
- Telugu (`te`)

Translations live under `apps/locale/<lang>/LC_MESSAGES/`. After
changing any translatable string, regenerate and compile the message
catalogues:

```bash
python manage.py makemessages -l hi -l ta -l te
python manage.py compilemessages
```

Product/category names have their own per-language fields on the model
(`name_hi`, `name_ta`, `name_te`, resolved via each model's
`localized_name()`) rather than going through Django's `.po`/`.mo`
catalogue, since that content is admin/shopkeeper-entered data, not
source-code strings.

## Application structure

```text
graminstock/
├── manage.py
├── config/
│   ├── settings/            # base.py (shared) + dev.py / production.py (see Deployment notes)
│   ├── urls.py              # root URLconf
│   ├── wsgi.py / asgi.py    # WSGI/ASGI entry points
├── apps/
│   ├── users/              # the one auth User (mobile-number login), OTP rate-limiting
│   ├── geography/           # Country→State→District→Mandal→Panchayat→Village hierarchy
│   ├── accounts/             # Customer profile: browsing, cart, checkout, orders, addresses, notifications
│   ├── shops/                 # Shopkeeper profile: dashboard, order management, shop profile
│   ├── products/               # Shared Product catalogue, ProductCategory, per-shop ShopProduct, Offers
│   ├── analytics/                # Offline (walk-in) sales records
│   ├── common/                    # Shared helpers used across apps (not a Django app itself —
│   │                               no models/migrations; auth flows, OTP utilities, validators, ...)
│   └── locale/                    # Translation catalogues, source (.po) and compiled (.mo) (hi, ta, te)
├── templates/              # Django templates, one subfolder per app
├── static/                 # CSS and JS (see Static and media configuration)
├── media/                  # User-uploaded photos (dev-time storage)
├── database_schema/        # Non-authoritative schema reference (ERD + pg_dump snapshot)
├── .env.example
├── .gitignore
└── requirements.txt
```

Each app under `apps/` follows Django's usual `models.py` /
`views.py` (or a `views/` package, for the larger apps) / `urls.py` /
`admin.py` / `tests.py` layout, and owns its own URL namespace
(`accounts:`, `shops:`, `products:`, `analytics:`, `geography:`) included
from `config/urls.py`.

## Deployment notes

There is no hosting configuration checked into this repository yet (no
Dockerfile, no `Procfile`, no WSGI/ASGI server pinned in
`requirements.txt`) — the notes below describe what production hosting
would still need, not a documented existing setup.

### Settings: `config.settings.dev` vs `config.settings.production`

Settings are split under `config/settings/`: `base.py` holds everything
shared, `dev.py` (the default — see `manage.py`/`config/wsgi.py`/
`config/asgi.py`) is just `base.py` unchanged, and `production.py`
layers the deployment hardening below on top and refuses to start if
key production values were left unset or at their local-dev defaults.
**Production must opt in explicitly:**

```bash
DJANGO_SETTINGS_MODULE=config.settings.production python manage.py migrate
```

(or set `DJANGO_SETTINGS_MODULE=config.settings.production` in the
process environment your app server starts with, so every management
command and every request uses it consistently). Verify the deployment
checklist yourself before going live:

```bash
DJANGO_SETTINGS_MODULE=config.settings.production python manage.py check --deploy
```

### What `config.settings.production` configures

- **`DEBUG=False`**, forced — not just defaulted, so `production.py`
  can never accidentally run with debug output exposed.
- **HTTPS redirect** (`SECURE_SSL_REDIRECT`) — on by default; disable
  via `DJANGO_SECURE_SSL_REDIRECT=False` only if a proxy/load balancer
  in front already redirects. If that proxy terminates TLS and forwards
  plain HTTP internally, also set `DJANGO_BEHIND_PROXY=True` so Django
  trusts its `X-Forwarded-Proto` header instead of redirect-looping
  forever — only do this if you actually control that proxy, since
  trusting the header unconditionally would let a client spoof it.
- **Secure cookies** (`SESSION_COOKIE_SECURE`, `CSRF_COOKIE_SECURE`) —
  always on; browsers will only ever send them back over HTTPS.
- **HSTS — left off (`SECURE_HSTS_SECONDS=0`) until you explicitly turn
  it on.** ⚠️ **Do not enable HSTS until HTTPS is confirmed working
  end-to-end in your environment.** Unlike a server-side redirect, HSTS
  tells the *browser* to refuse plain HTTP to this host entirely for
  the next `DJANGO_SECURE_HSTS_SECONDS` — a visitor whose browser has
  already cached a broken HSTS policy can't reach the site at all until
  it expires, with no override. Once HTTPS is verified working, ramp up
  gradually (e.g. a few minutes first, confirm nothing broke, then the
  commonly-recommended 31536000 = 1 year) before adding
  `DJANGO_SECURE_HSTS_INCLUDE_SUBDOMAINS` / `DJANGO_SECURE_HSTS_PRELOAD`.
- **`CSRF_TRUSTED_ORIGINS`** — required (`DJANGO_CSRF_TRUSTED_ORIGINS`,
  full origins with scheme); without it every POST (login, checkout,
  ...) is rejected once served over HTTPS.
- **`SECURE_CONTENT_TYPE_NOSNIFF=True`** — stops a browser from
  guessing an uploaded file "looks like" HTML/JS and running it instead
  of treating it as the image it's declared as.
- **TLS to PostgreSQL itself** (`sslmode=require`) — on by default;
  disable via `DB_SSL_REQUIRE=False` only if the database is reachable
  exclusively over an already-private connection.
- **Startup fails loudly**, rather than booting insecurely, if
  `SECRET_KEY` isn't a real 50+ character value (not the `.env.example`
  placeholder), `ALLOWED_HOSTS`/`CSRF_TRUSTED_ORIGINS` were left at
  local-dev defaults or empty, or `DB_USER`/`DB_PASSWORD`/
  `EMAIL_HOST_USER`/`EMAIL_HOST_PASSWORD` are missing.

Generate a real production secret key with:

```bash
python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
```

### Everything else

- **Never run `manage.py runserver` in production** — it's
  single-threaded, unoptimized, and not hardened. Serve
  `config.wsgi.application` (or `config.asgi.application`, for async)
  through a real application server such as Gunicorn or uWSGI, behind a
  reverse proxy (e.g. nginx).
- Run `python manage.py collectstatic` as part of the deploy step, and
  serve `STATIC_ROOT` directly from the web server (or a CDN) rather
  than through Django.
- Serve `MEDIA_ROOT` (or migrate to an object store such as S3) the same
  way, with execute permission denied on that directory — Django
  serving user-uploaded media directly does not scale and isn't used
  here even in development except via the `DEBUG`-only static helper in
  `config/urls.py`. Uploaded images (shop photo/logo, product photo)
  are already validated on the way in — real, decodable image data
  under 5MB in an allowed format — by
  `apps.common.validators.validate_image_upload`, not trusted by
  filename or browser-supplied Content-Type.
- Point `DB_HOST`/`DB_PORT`/credentials at the production PostgreSQL
  instance via environment variables, not by editing any settings file.
- Use a real transactional email provider (or Gmail with an app
  password, as configured here) for `EMAIL_*` in production — the
  console email backend is for local development only, and OTP delivery
  depends on this actually working.
- Run `python manage.py migrate` as part of every deploy.
