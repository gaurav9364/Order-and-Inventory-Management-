# OrderFlow 2.0 — Order & Inventory Management

A local full-stack application built with **Python, FastAPI, SQLAlchemy, PostgreSQL, Redis, Alembic, Pytest, Docker, HTML5, CSS3, and vanilla JavaScript**. The frontend is served by FastAPI: there is no React, Node.js, npm or separate frontend server to install.

## Dashboard and API

- Overview: confirmed order value, customer count, order count, low-stock products, sales chart, order status and recent orders.
- Customers: list, create, edit and deactivate.
- Products: list, create, edit price/name and activate/deactivate.
- Inventory: stock adjustments and low-stock indicators (five units or fewer).
- Orders: create multi-line orders, show price snapshots and shipping, inspect and cancel.
- Analytics: confirmed order value and status breakdown with live database data.
- Team access: admins create accounts and view staff roles.
- API: typed Pydantic validation, transaction and row locking, idempotency, Redis cache-aside, shipping adapter with retries, Alembic migrations, Swagger, automated tests.

No public signup or default admin password. Administrators are created interactively on the local server; passwords are hashed with salted scrypt. Expiring opaque bearer sessions are stored as SHA-256 token digests in PostgreSQL. The browser keeps a bearer token in sessionStorage for the current tab. Logout revokes it; expired or invalid sessions cannot access business endpoints.

| Role | Read records/analytics | Customers, stock, orders | Create/edit products | Team accounts |
|---|---|---|---|---|
| ADMIN | Yes | Yes | Yes | Yes |
| OPERATOR | Yes | Yes | No | No |
| VIEWER | Yes | No | No | No |

Permissions are enforced in the Python API, not just by hiding frontend buttons. The shipping service is a demo HTTP provider, not a real courier booking or payment system. All amounts are INR and analytics excludes cancelled orders from confirmed value. This is a local portfolio application, not a production authentication implementation.

## Upgrade from OrderFlow 1.0 (Windows + VS Code)

Your first version created a volume named `orderflow_postgres_data`. Version 2.0 adds migration `0002` (users and auth_sessions) without changing existing customers, products, orders or order items.

1. Start Docker Desktop. Open your **old** project folder in VS Code, then **Terminal > New Terminal** (PowerShell).
2. If needed, restore Docker to the current terminal:
   `$env:Path += ";$env:LOCALAPPDATA\Programs\DockerDesktop\resources\bin"`
3. Back up the existing database before replacing anything:
   ```powershell
   docker compose -p orderflow exec db pg_dump -U orderflow -d orderflow -f /tmp/orderflow_backup.sql
   docker compose -p orderflow cp db:/tmp/orderflow_backup.sql .\orderflow_backup.sql
   ```
   Confirm `orderflow_backup.sql` exists. Keep the backup private and outside the new project. If credentials differ, use the existing database user/name. If the old database is not running, start it first.
4. Stop the original project without removing volumes:
   ```powershell
   docker compose -p orderflow down
   ```
   **Never add `-v`**. It deletes the project's data volume.
5. Extract `OrderFlow_FullStack.zip` into a new folder. Open the new inner `orderflow` folder in VS Code (the folder containing `compose.yaml` and `frontend\`).
6. Copy the old `.env` to the new folder, or create it with the example if credentials were unchanged:
   ```powershell
   Copy-Item .env.example .env
   ```
   Skip this command if you already copied your existing `.env`. Don't change initialized PostgreSQL credentials.
7. Run from the new folder:
   ```powershell
   docker compose -p orderflow config --quiet
   docker compose -p orderflow up --build -d
   docker compose -p orderflow ps
   docker compose -p orderflow logs --tail=80 api
   ```
   Using the same project name `orderflow` reuses the existing data volume. The API upgrades the schema automatically. All four services should become healthy. If you instead want a blank independent database, use a different project name consistently and different host ports, but do not delete the original volume.
8. One-time admin creation:
   ```powershell
   docker compose -p orderflow exec api python -m scripts.create_admin
   ```
   Enter your name, email and a new password (12–128 characters), then confirm it. Hidden characters when typing a password are normal. No default password. This script deliberately does not overwrite existing accounts. If the email already exists, sign in with the existing credentials or create another administrator with a different address.
9. Open **http://localhost:8000/app/** and sign in with the account you just created. http://localhost:8000/ redirects to the app. Swagger remains at http://localhost:8000/docs. The demo shipping provider is http://localhost:8001/docs.
10. Create or view customers/products, place an order, see inventory change, then cancel the order. Existing records will appear in the dashboard. Create a Viewer account in Team access, sign out and sign in as that account to confirm write buttons are unavailable. The API enforces the same rules.

## Fresh setup

Install Docker Desktop with WSL 2, extract the archive to a folder, open inner `orderflow`, copy `.env.example` to `.env`, follow steps 7–10. No frontend setup or separate Python install is required. Use `docker compose -p orderflow down` to stop, `docker compose -p orderflow up -d` to restart. For changes rebuild `docker compose -p orderflow up --build -d`.

Host ports: app/API 8000, demo shipping 8001, PostgreSQL 15432. Redis deliberately has no exposed host port, avoiding the previous Windows 6379 conflict. Internal PostgreSQL still uses `db:5432` and Redis uses `redis:6379`. To inspect Redis: `docker compose -p orderflow exec redis redis-cli`. To inspect DB: `docker compose -p orderflow exec db psql -U orderflow -d orderflow`.

## Testing

Check http://localhost:8000/ready. It should report database and Redis OK.

Run the actual API smoke test as your admin (enter email and password when prompted):
```powershell
docker compose -p orderflow exec api python scripts/smoke.py
```
It creates unique demo data, validates the complete order lifecycle, cache, shipping quote, duplicate request, conflict, and cancellation. It leaves demonstration rows, not production records.

Fast tests (uses SQLite and fake Redis; concurrency cases skip):
```powershell
docker compose -p orderflow exec api python -m pytest -q
```
For full PostgreSQL + Redis tests, create the separate testing database once (if it already exists, skip):
```powershell
docker compose -p orderflow exec db createdb -U orderflow orderflow_test
docker compose -p orderflow exec -e TEST_DATABASE_URL=postgresql+psycopg://orderflow:orderflow_dev@db:5432/orderflow_test -e TEST_REDIS_URL=redis://redis:6379/0 api python -m pytest -q
```
Always use the dedicated `orderflow_test` database; tests intentionally wipe fixture records. Do not point them at your real application database. Check migration status:
```powershell
docker compose -p orderflow exec api alembic current
docker compose -p orderflow exec api alembic check
```

### Swagger after authentication

`POST /api/v1/auth/login` accepts JSON email/password and returns an access_token. Copy ONLY that token. In Swagger click **Authorize**, paste the token in the bearer field (without the word Bearer), authorize and close. Use the protected business routes as before. `POST /api/v1/auth/logout` revokes the token. For a new order add an Idempotency-Key header. The frontend does this automatically for each order form.

## Architecture and files

```text
frontend/         index.html, styles.css, app.js
app/main.py       FastAPI routes, dashboard, static UI
app/auth.py       Password hashing, login/logout, sessions, roles
app/models.py     SQLAlchemy business tables and account/session tables
app/orders.py     Transactional ordering, inventory locking, idempotency
app/cache.py      Redis cache-aside/invalidation
app/shipping.py   HTTP provider adapter with retry
app/mock_shipping.py  Independent demo shipping API
alembic/versions/0001...  Original database
alembic/versions/0002_add_auth.py  New migration
scripts/create_admin.py  Interactive first admin
scripts/smoke.py  End-to-end API checks
tests/            Business, concurrency, auth, UI assets
compose.yaml      API, shipping, PostgreSQL, Redis
```

The frontend uses the browser Fetch API and same-origin backend routes. Chart bars and order-status visualization are CSS; all values are fetched from the API. The API computes monetary values using Decimal and PostgreSQL NUMERIC. The dashboard aggregate reflects actual database counts. Frontend filters/search/pagination operate over loaded records; this is intended for modest local datasets. Business data is shared across workspace roles; not a multi-tenant application.

## Production considerations

Use HTTPS, managed secrets, hardened token/session storage, identity workflows (password reset, MFA, account deactivation), login abuse/rate limits, monitoring and stricter browser-session design before any public deployment. No real payment or shipment booking, and no production SLA. Keep `.env`, backup SQL, local credentials and database dumps out of Git. All published ports bind only to loopback.
