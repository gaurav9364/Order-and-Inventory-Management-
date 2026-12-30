# OrderFlow 2.0 validation

Validated 30 December 2026, Python 3.12, PostgreSQL 16.2, Redis 6.2.14.

- Fast tests: 25 passed, 2 PostgreSQL concurrency cases skipped as expected.
- Full test suite: 27 passed, 0 failed, with one dependency deprecation warning (Starlette/AnyIO). Includes the original 19 business tests, authentication/password hashing, role enforcement, logout and expiry, dashboard values and UI asset serving.
- Migration: initialized 0001, inserted an existing customer, applied 0002, confirmed the existing row was still present. Alembic check found no new migration operations.
- Live HTTP smoke test with the real PostgreSQL and Redis services and a separate shipping HTTP process passed: authenticated creation, MISS/HIT cache, idempotent replay, conflict and insufficient inventory, order cancellation/restock and logout.
- Browser end-to-end: Chromium at 1440px desktop and 390px mobile; signed in as admin, created a customer and product, submitted an order, verified value and low stock, adjusted stock, viewed/cancelled order, created viewer, signed out and signed in as viewer, confirmed restricted UI, reloaded authenticated session, used mobile navigation and signed out. No JavaScript runtime errors; mobile document did not horizontally overflow. Visual review completed.
- No frontend build tooling or hosted dependencies. HTML/CSS/JS served from FastAPI. Compose YAML parsed and reviewed; no Docker Engine in this environment, so the upgraded Compose runtime remains to be verified on the user's Windows machine.
- User creation requires an interactive admin bootstrap; no hardcoded account in the deployed database. Test accounts are confined to automated tests.
- Local portfolio demo only: mock shipping quote, no real payment/booking, no public deployment hardening, password recovery or MFA. Session tokens are opaque and hashed in the database; the browser uses sessionStorage. See README for security caveats.
