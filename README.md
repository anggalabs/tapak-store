# TAPAK: Shoe Store Target Application for the SOC Lab

TAPAK is a Flask-based e-commerce web application for a fictional shoe store. It is the **target system** of the
Security Operations Center (SOC) laboratory built by the RKS 3A Malam team for the Project-Based Learning course
**RKS-313 (Well Architected SOC 13)**, Cybersecurity Engineering Study Program, Politeknik Negeri Batam.

Customers can browse the catalog, place orders, and upload proof of payment. Administrators can manage products,
orders, users, and sales reports. All security-relevant activity is written to a structured log that is collected and
analyzed by Wazuh.

> [!WARNING]
> **For isolated lab environments only.** TAPAK contains deliberately vulnerable code paths that can be enabled through
> `VULN_*` switches (SQL injection, IDOR, stored XSS, price manipulation, and unauthenticated admin access) to support
> controlled attack scenarios. The seeded accounts also use intentionally weak passwords. Do not deploy this application
> on a public network or expose it to the internet.

## Table of Contents

1. [Overview](#1-overview)
2. [Features](#2-features)
3. [Lab Architecture](#3-lab-architecture)
4. [Running Locally](#4-running-locally)
5. [Deploying to srv-web](#5-deploying-to-srv-web)
6. [Configuration Reference](#6-configuration-reference)
7. [Vulnerability Switches](#7-vulnerability-switches)
8. [Security Logging for Wazuh](#8-security-logging-for-wazuh)
9. [Form Validation Rules](#9-form-validation-rules)
10. [Project Structure](#10-project-structure)
11. [Contributing](#11-contributing)
12. [Changelog](#12-changelog)

---

## 1. Overview

| Aspect | Details |
|---|---|
| Language and framework | Python 3, Flask (application factory and blueprints), SQLAlchemy 2, Flask-Migrate (Alembic), Flask-WTF/WTForms, Jinja2 |
| Database | MySQL 8.4. In the lab, the application uses the `db-primary` VM (192.168.30.10); for local development, a local MySQL instance. SQLite is used only by the automated test suite |
| Runtime | Docker container `tapak` (Gunicorn) on the `srv-web` VM (192.168.10.10), behind a ModSecurity web application firewall |
| Password hashing | scrypt |
| Automated tests | 48 pytest tests, runnable against in-memory SQLite (fast) or a real MySQL database |

### Seeded accounts

The following accounts are created on first start. Their passwords are intentionally weak to support brute-force
testing in the lab.

| Username | Password | Role |
|---|---|---|
| `admin` | `Admin#2026` | Administrator |
| `budi` | `password123` | Customer |
| `sari` | `qwerty123` | Customer |
| `andi` | `123456` | Customer |

All product brands in the seeded catalog are fictional.

## 2. Features

### Customer (web)

| Feature | Route |
|---|---|
| Sign up (including full name), sign in, sign out | `/register`, `/login`, `/logout` |
| Home page and catalog with search, category filter, price range filter, and pagination | `/`, `/products` |
| Product details with available sizes, quantity selection, and reviews | `/products/<id>` |
| Shopping cart (add, change quantity, remove) | `/cart`, `/cart/update/<index>`, `/cart/remove/<index>` |
| Checkout: order summary and shipping details (recipient, phone, address, optional note) | `/checkout` |
| Order history and proof-of-payment upload | `/orders`, `/orders/<id>` |

### Administrator (web panel at `/panel`)

- Administrators are redirected to the panel dashboard (`/panel/`) immediately after signing in.
- Product management: create, update, and delete products, including photo, stock, and **size range** (for example, 39–44).
- Payment verification: review each order with its shipping details and proof of payment, then approve or reject it.
  Rejecting a payment restores the reserved stock.
- User management: view accounts with their full names, and activate, deactivate, or delete them.
- Sales reports by date range, exportable to CSV or Excel.

### REST API (Bearer token, used in attack scenarios)

| Group | Endpoints |
|---|---|
| Public and customer | `GET /api/health`, `POST /api/register`, `POST /api/login`, `GET /api/products`, `GET /api/products/search`, `GET`/`POST /api/products/<id>/reviews`, `GET`/`POST /api/orders`, `GET /api/orders/<id>` |
| Administrator | `GET /admin/stats`, `GET /admin/users`, `GET /admin/orders`, `POST /admin/products`, `PUT /admin/products/<id>`, `DELETE /admin/products/<id>` |

### Business rules for stock and sizes

- The store sells EU sizes 36–46. Customers can only select sizes within the range defined for each product.
- Quantities in the cart and in orders cannot exceed available stock.
- Stock is reduced when an order is placed and restored when an administrator rejects the payment.
- Size and stock validation applies to both the web interface and the API, regardless of the `VULN_*` settings.

## 3. Lab Architecture

```
Analyst / attacker (SIEM zone, 192.168.20.0/24)
        |
        | HTTPS
        v
srv-web (WEB zone, 192.168.10.10)
  waf    Nginx + ModSecurity + OWASP CRS   172.20.0.2, ports 80/443
    |
    v    Docker network tapak-net
  tapak  Gunicorn + Flask, port 5000       172.20.0.10
           logs    -> /var/log/toko/app.log  (read by the Wazuh Agent)
           uploads -> /var/lib/toko-uploads
    |
    | TCP 3306 only
    v
db-primary (DB zone, 192.168.30.10)       MySQL 8.4

Wazuh Agent (srv-web) ---> Wazuh Manager (SIEM zone, 192.168.20.10)
```

Traffic between zones is enforced by an OPNsense firewall. The application container is reachable only through the
WAF, and the database accepts connections only from `srv-web` and the backup server.

## 4. Running Locally

The application **runs only on MySQL**. If `DATABASE_URL` is empty or does not point to MySQL, the application refuses
to start and prints instructions for setting it. SQLite is reserved for the automated tests.

A developer laptop cannot use the lab database (`db-primary`), because the firewall allows port 3306 only from
`srv-web` and the backup server. Run MySQL on your own machine for local testing.

All commands below are executed in **Windows PowerShell from the project root** (`tapak-store`).

### 4.1 Prepare the Python environment (one-time)

```powershell
py -3.12 -m venv .venv                 # use the Windows python.exe, not an MSYS2 Python
.\.venv\Scripts\Activate.ps1           # the prompt changes to (.venv)
python -m pip install -r requirements-dev.txt
```

### 4.2 Prepare a local MySQL database (one-time, choose one option)

**Option A: Docker Desktop** (recommended; same MySQL version as the lab)

```powershell
docker compose up -d                   # wait until `docker compose ps` reports (healthy)
```

**Option B: MySQL Installer 8.4 for Windows, or XAMPP/Laragon (MariaDB)**

Make sure the MySQL service is running, then create the databases and the application user:

```powershell
Get-Content db\init-lokal.sql | mysql -u root -p
```

Both options create the `toko` and `toko_test` databases and a `toko` user with the password `tokolokal2026`.
This password is for local development only and must never be used in the lab.

### 4.3 Configure and start the application

```powershell
copy env.lokal.example .env            # one-time; .env is excluded from version control
python wsgi.py
```

On the first run, the console shows `Running upgrade ... -> 0003`, `produk baru ditambahkan: 12`, and
`seed selesai`. Open `http://localhost:5000`. Press `Ctrl + C` to stop the server.

For subsequent sessions, activate the virtual environment with `.\.venv\Scripts\Activate.ps1` and run
`python wsgi.py`. If you use Docker, make sure the MySQL container is running (`docker compose up -d`).

### 4.4 Run the automated tests

```powershell
python -m pytest -q                                       # in-memory SQLite: 48 passed
$env:TEST_DATABASE_URL="mysql://toko:tokolokal2026@127.0.0.1:3306/toko_test"
python -m pytest -q                                       # same suite against a real MySQL database
Remove-Item Env:TEST_DATABASE_URL
```

> [!CAUTION]
> Running the tests against MySQL **drops all tables** in the target database. Always use `toko_test`, never `toko`.

## 5. Deploying to srv-web

### 5.1 Install or update

Run the following commands in a **terminal on `srv-web`** as a user with `sudo` privileges, from the source directory
`~/tapak-store`.

**Step 1. Record the settings of the running container.** The WAF forwards requests to the `tapak` container on the
Docker network `tapak-net`, so the new container must use the same network and IP address.

```bash
sudo docker inspect tapak --format '{{range $n, $v := .NetworkSettings.Networks}}{{$n}} {{$v.IPAddress}}{{end}} | ports={{json .HostConfig.PortBindings}} | mounts={{range .Mounts}}{{.Source}}:{{.Destination}} {{end}}'
```

In the reference lab the expected output is `tapak-net 172.20.0.10`. If your output differs, use the values it reports.

**Step 2. Prepare `.env` and the host directories** (first installation only; updates reuse the existing `.env`):

```bash
cp .env.example .env && nano .env      # set DATABASE_URL, SECRET_KEY, VULN_*, TRUSTED_PROXIES
sudo mkdir -p /var/log/toko /var/lib/toko-uploads
```

**Step 3. Build the image and recreate the container:**

```bash
sudo docker build -t tapak-store .
sudo docker rm -f tapak
sudo docker run -d --name tapak --restart unless-stopped --network tapak-net --ip 172.20.0.10 \
  --env-file .env -v /var/log/toko:/srv/logs -v /var/lib/toko-uploads:/srv/uploads tapak-store
sudo docker logs tapak
```

**Step 4. Verify the deployment.** `sudo docker ps` must show both `tapak` and `waf` with status `Up`, and the store
must load through the WAF over HTTPS (for example, `https://192.168.10.10`).

### 5.2 Updates that change the database schema

Some releases add database columns: migration `0003` (November 2026: `products.size_min` and `products.size_max`)
and migration `0004` (December 2026: `users.full_name` and the `orders.ship_*` shipping columns). Migrations run
automatically when the container starts, but the application account `toko` does not normally hold the `ALTER`
privilege, so apply schema-changing updates in this order:

1. **Back up the database first.** On `backup-srv`, run `/usr/local/bin/backup-toko.sh; echo "exit=$?"`.
   The result must be `exit=0`.
2. **Grant temporary privileges.** On `db-primary`, in the `mysql` client as root:
   ```sql
   GRANT ALTER, CREATE, INDEX ON toko.* TO 'toko'@'192.168.10.10';
   ```
3. **Rebuild and restart the container** as described in Section 5.1, Steps 1, 3, and 4. Do not overwrite the existing `.env`.
4. **Check the container log.** `sudo docker logs tapak` must contain the upgrade line for the new migration (for example,
   `Running upgrade 0003 -> 0004`) and `produk baru ditambahkan: N`. A count of `0` on later updates confirms that no
   products were duplicated.
5. **Revoke the temporary privileges.** On `db-primary`:
   ```sql
   REVOKE ALTER, CREATE, INDEX ON toko.* FROM 'toko'@'192.168.10.10';
   ```

Existing data is preserved. Existing products receive the size range 36–46 (migration `0003`), and existing accounts and
orders keep empty full-name and shipping fields (migration `0004`).

## 6. Configuration Reference

All configuration is read from environment variables (loaded from `.env` when present). No secrets are stored in the
source code. Use `.env.example` as the template for `srv-web` and `env.lokal.example` as the template for local
development.

| Variable | Required | Default | Description |
|---|---|---|---|
| `DATABASE_URL` | Yes | – | MySQL connection string, for example `mysql://toko:PASSWORD@192.168.30.10:3306/toko`. Special characters in the password must be URL-encoded (`@` → `%40`, `#` → `%23`) |
| `SECRET_KEY` | Yes (in the lab) | Insecure placeholder | Key used to sign sessions and tokens. Always set a long random value |
| `LOG_FILE` | No | `logs/app.log` (container: `/srv/logs/app.log`) | Path of the security log read by the Wazuh Agent |
| `UPLOAD_DIR` | No | `uploads/` (container: `/srv/uploads`) | Storage for product photos and proof-of-payment files |
| `TRUSTED_PROXIES` | No | Empty | Comma-separated IPs or CIDR ranges whose `X-Real-IP`/`X-Forwarded-For` headers are trusted. Set this to the WAF address (`172.20.0.2` in the lab) |
| `COOKIE_SECURE` | No | `0` | Set to `1` when the site is served over HTTPS so that the session cookie is sent only over HTTPS |
| `PORT` | No | `5000` | Listening port for `python wsgi.py`. The Docker image always listens on port 5000 |
| `VULN_SQLI`, `VULN_IDOR`, `VULN_XSS`, `VULN_PRICE`, `VULN_ADMIN` | No | `0` | Vulnerability switches; see [Section 7](#7-vulnerability-switches) |
| `TEST_DATABASE_URL` | No | – | When set, the test suite runs against this MySQL database instead of SQLite |

Additional built-in limits: maximum request size 3 MB, maximum image size 2 MB, and 12 products per catalog page.
Session cookies are always `HttpOnly` with `SameSite=Lax`.

## 7. Vulnerability Switches

Each switch is configured in `.env`. A value of `1` enables the vulnerable behavior; any other value keeps the secure
behavior.

| Switch | Behavior when set to `1` |
|---|---|
| `VULN_SQLI` | `/api/products/search` builds a raw SQL query from user input (SQL injection) |
| `VULN_IDOR` | `/api/orders/<id>` does not verify order ownership (insecure direct object reference) |
| `VULN_XSS` | Review content is stored and rendered without escaping (stored XSS) |
| `VULN_PRICE` | The unit price supplied by the client is trusted when an order is created through the API |
| `VULN_ADMIN` | The admin API under `/admin/*` is accessible without authentication |

The web pages (`/products`, `/panel`) use the ORM and are not affected by `VULN_SQLI` or `VULN_ADMIN`.
`GET /api/health` reports which switches are currently active, which is useful for verifying a deployment before
running attack scenarios.

## 8. Security Logging for Wazuh

The application writes one event per line to `LOG_FILE` (`/var/log/toko/app.log` on `srv-web`) and to standard output
(visible through `docker logs`). Each line follows the format `UTC-TIMESTAMP LEVEL event=NAME key=value ...`:

```
2026-12-14T21:06:51.436Z WARNING event=LOGIN_FAILED user=budi ip=192.168.20.5 reason=bad_password ua="Mozilla/5.0 ..."
```

| Category | Events |
|---|---|
| Authentication | `LOGIN_OK`, `LOGIN_FAILED` (`bad_password`, `unknown_user`, `inactive`), `LOGOUT`, `REGISTER_OK`, `REGISTER_FAILED` |
| Administration | `ADMIN_ACCESS` (granted or denied), `PRODUCT_CREATE`, `PRODUCT_UPDATE`, `PRODUCT_DELETE`, `USER_STATUS`, `USER_DELETE`, `REPORT_EXPORT` |
| Transactions | `ORDER`, `ORDER_ACCESS_DENIED`, `PAYMENT_PROOF_UPLOADED`, `PAYMENT_DECISION` |
| Other | `SEARCH`, `SERVER_ERROR` |

- **Log integrity:** values containing spaces, quotes, or line breaks are JSON-escaped, so user input cannot inject
  additional log lines.
- **Client IP address:** the `X-Real-IP` and `X-Forwarded-For` headers are trusted only when the connection comes from
  an address listed in `TRUSTED_PROXIES`. Otherwise, the direct connection address is logged.

## 9. Form Validation Rules

Validation is enforced on the **server** (`tapak/forms.py`). Client-side validation (`tapak/static/app.js`) provides
faster feedback and **reads the same rules**, so required and optional fields are defined in a single place.

- Required fields are marked with **\*** and carry the HTML `required` attribute.
- Optional fields are labeled **(opsional)** and may be left empty.

| Form | Required fields | Optional fields |
|---|---|---|
| Sign in | Username, password | – |
| Sign up | Full name (3–100 characters, must contain letters), username (3–50 characters), email, password (minimum 8 characters, letters and digits), password confirmation | – |
| Product (admin) | Name, brand, category, price (0 allowed), stock (0 allowed), minimum size, maximum size (36–46, maximum ≥ minimum) | Description, photo |
| Add to cart | Size (within the product range), quantity (1–10, not exceeding stock) | – |
| Change cart quantity | Quantity (1–10; the total for the same product in the cart must not exceed stock) | – |
| Checkout | Recipient name (3–100 characters), phone number (9–15 digits, optional leading +), shipping address (10–255 characters) | Note to the seller (maximum 255 characters) |
| Review | Rating, review text | – |
| Catalog filter | – | Keyword, category, minimum price, maximum price (maximum ≥ minimum) |
| Sales report | – | Start date, end date (end ≥ start) |

**Adding a new field:** attach an `InputRequired`/`DataRequired` validator for a required field, or `Optional()` for an
optional field, and render it with the `field()` macro. The label marker and the `required` attribute are applied
automatically. User-facing messages are written in Indonesian.

## 10. Project Structure

```
wsgi.py               Entry point: run migrations, seed data, then serve the application
tapak/
  __init__.py         create_app() and init_database()
  config.py           Configuration from environment variables, categories, size limits (36–46)
  models.py           Data models: User, Product, Order, OrderItem, Review
  forms.py            Forms and validation rules (required/optional)
  services.py         Sign-in, sign-up, and order creation (size and stock checks)
  seed.py             Seeded accounts and products
  security.py         Password hashing, API tokens, web sessions
  logs.py             Security log writer and client IP resolution
  uploads.py          Image validation and storage
  blueprints/         Web: auth.py, shop.py, admin_web.py · JSON API: api.py, admin_api.py
  templates/          Jinja2 templates
  static/             style.css and app.js (client-side validation)
migrations/versions/  0001 baseline · 0002 web feature columns · 0003 product size range · 0004 customer and shipping data
tests/                pytest test suite
db/                   SQL scripts for local MySQL (toko user, toko and toko_test databases)
docs/                 Requirement mapping and GitHub issue plan
docker-compose.yml    Local MySQL 8.4 for development (not used on srv-web)
.env.example          Environment template for srv-web
env.lokal.example     Environment template for local development
```

## 11. Contributing

Please read [CONTRIBUTING.md](CONTRIBUTING.md) before making changes. In summary:

- Do not push directly to `main`. Each change uses its own branch named `name/topic` and is submitted as a pull request.
- All pull requests are reviewed and merged by the team lead.
- Never commit `.env` files, passwords, or tokens.

## 12. Changelog

### December 2026 (alignment with checklist FR-001 to FR-011)

- **FR-006:** item quantities can be changed directly in the cart. The new quantity must be 1–10, and the total for the
  same product across cart lines must not exceed stock.
- **FR-006:** checkout is now a dedicated page with an order summary and a shipping details form (recipient name, phone
  number, address, and an optional note), validated on the server. Shipping details appear on the order page and in the
  admin order list. Orders created through the REST API do not require shipping details, so API attack scenarios are
  unchanged.
- **FR-001:** sign-up now requires a full name, which is shown in the admin user list. Existing accounts are unaffected.
- Migration `0004` adds `users.full_name` and `orders.ship_name`, `ship_phone`, `ship_address`, and `ship_note`.
  Deploy it following Section 5.2.
- The test suite grew from 45 to 48 tests.

### November 2026 (following lecturer feedback)

- Administrators are redirected to the panel dashboard immediately after signing in.
- **Size validation:** administrators define a size range for each product (36–46, maximum ≥ minimum). Product pages
  display only sizes within that range, and the server rejects out-of-range sizes from both the web interface and the API.
- **Required and optional field validation fixed.** Previously, every field was treated as required because the form
  macro rendered `required="None"` for optional fields. Required fields are now marked with \*, optional fields are
  labeled, and error messages are displayed in Indonesian.
- **Bug fixes:**
  - Price and stock values of 0 were incorrectly rejected.
  - Non-numeric input produced error messages in English.
  - Orders could exceed available stock.
  - Cart error messages did not explain the cause of the error.
- Added 12 new products, including the new **formal** category, for a total catalog of 36 products.
- The test suite grew from 39 to 45 tests.
- MySQL is now mandatory; the silent fallback to SQLite when `DATABASE_URL` is empty has been removed. Added local MySQL
  support for development (`docker-compose.yml` or `db/init-lokal.sql`), automatic `.env` loading, and the option to
  run the full test suite on MySQL. All 45 tests pass on both SQLite and MySQL.
