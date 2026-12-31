# Political Accountability Platform

PAP tracks India's elected representatives, their promises, and public spending. Each published fact cites a source. This repository runs the Django API and Celery workers for the project.

## Run locally

Install Docker with Docker Compose v2.24 or newer. Run these commands from this repository.

Copy `.env.example` to `.env` and set `POSTGRES_PASSWORD`. Generate a password for a new database volume. If you already have a volume, use the password configured for `POSTGRES_USER`.

Start PostgreSQL.

```sh
docker compose up -d db
```

In your PostgreSQL GUI, connect to `127.0.0.1:5432` and open the `postgres` database. The default local username is `pap`. Use the password from `.env`. Create `pap` from `template0`, connect to it, and run `database/dev.sql` in the query editor. Then run `database/seeds/bootstrap.sql` once: it adds the service accounts, roles, the `in` and `kl` states and their partitions. Any session that writes rows must first run `SET LOCAL pap.user_id = '<user id>'` inside its transaction.

Start the API, Redis, and Celery.

```sh
docker compose up -d --build --wait
docker compose ps
```

- [API liveness](http://localhost:8000/health/)
- [PostgreSQL readiness](http://localhost:8000/health/ready/)

Stop the local containers with `docker compose down`.

## Daily clean-up of readers' details

On the dev server the `cleaner` service deletes readers' old codes and sessions, and accounts not used for 12 months, once a day and at every start, also while the reader pages are switched off. The deploy starts it and waits until its first run has worked. To see the last run:

```sh
docker compose -p pap-dev-server exec cleaner python manage.py healthcheck cleaner
```

A failed run is logged as an error (an alert when `SENTRY_DSN` is set) and tried again after an hour.

## Rebuild a database without losing facts

Some sourced facts are in no collection sheet: the state's name, its 14 districts, and the heads and deputies of 23 local bodies. They are kept in `pap/ingest/reference/kl_curated_facts.json`. `load_collection` adds the districts before it reads the sheet, so that seats and local bodies can link to them, and the other missing facts after the upload. If you built the database another way, add them yourself. The command never changes a value that is already there.

```sh
docker compose exec web python manage.py load_curated_facts --check
docker compose exec web python manage.py load_curated_facts
```

Both commands end with a count of the districts, and of the local bodies and seats that name their district. On a complete database every line is full, such as `districts: 14 of 14`, `local bodies that name their district: 31 of 31` and `seats that name their district: 32 of 32`. A yellow line means that something is missing: check the district columns of the Seats and Local bodies tabs, then load the sheet again.

Corrections typed in the staff console are only in the database. Take a `pg_dump` before you replace it.

## Check a works report from the MPLADS portal

The portal can cut a long report without saying so: a download of all Kerala MPs stopped at 2,000 rows. Download one MP at a time, then run this before you copy anything into the collection sheet. It only reads the files.

```sh
docker compose exec web python manage.py check_mplads_export "Works Recommended.xlsx" "Works Sanctioned.xlsx"
```

Each file must say `complete`: its rows are numbered without a gap and its amounts add up to its own "Grand Total". Do not use a file that says `NOT COMPLETE`.

## Make small copies of the portraits

A portrait over 50 kB gets a small copy when it is uploaded or loaded. Run this once on a server that already has portraits. It writes only the small copies and changes no original and no record. `--check` only counts.

```bash
docker compose exec web python manage.py shrink_portraits --check
docker compose exec web python manage.py shrink_portraits
```

## Connect a live spreadsheet

Admins can load a spreadsheet from the staff console (Live data import) without uploading a file. The spreadsheet must follow the data collection template.

1. Apply alter `0028`.
2. Share the Google Sheet as "Anyone with the link: Viewer". The server reads it without an account.
3. Set `PAP_LIVE_SHEETS` in the server's environment file, one `code|Name|address` for each spreadsheet, separated by `;`, and restart. For example: `PAP_LIVE_SHEETS='collection|Collection sheet|https://docs.google.com/spreadsheets/d/<id>/edit'`.

`PAP_ARCHIVE_DIR` must be set: previews are kept there for a week, never in the database. Nothing is saved until an admin has confirmed twice; every confirmed import is a row of `import_run`. See section 38 of [API_REFERENCE.md](API_REFERENCE.md).

## Run tests

Create `pap_test` from `template0` and load `database/dev.sql`, then `database/seeds/bootstrap.sql`, through the PostgreSQL GUI. Run the checks from the dev container.

```sh
docker compose exec -e DJANGO_SETTINGS_MODULE=config.settings.test web pytest
docker compose exec web ruff check .
docker compose exec web mypy .
```

Every public answer that a test gets is held against the OpenAPI file (`GET /api/v1/schema`). When you change an answer on purpose, the test fails and names the field. Learn the new shape, look at the diff, and commit `pap/api/schema/answers.json`:

```sh
docker compose exec -e DJANGO_SETTINGS_MODULE=config.settings.test -e PAP_LEARN_ANSWERS=1 web pytest pap
```

Real data has empty fields that the tests' data does not. After a large data load, also learn from a running server (it only reads): `python manage.py learn_api_schema https://pap-api.devwithpranav.in`. To take a removed field out, delete the file and learn everything again.

## Open data releases

```sh
python manage.py build_release 2027-02 --check
python manage.py build_release 2027-02
```

The first command builds, counts and deletes. The second publishes to `<PAP_MEDIA_DIR>/releases/2027-02/`, and `GET /api/v1/releases` lists it at once. It refuses until `PAP_RELEASE_LICENCE` is set, such as `ODbL-1.0`: the owner has not chosen the licence yet. A release is never changed; a correction goes into the next one.

## Staff sign-in

The staff API under `/staff/v1/` needs a signed-in account. Nobody can sign up. The database manager creates the first admin, and admins create every other account and grant its roles through `/staff/v1/users`. The roles are admin, editor, checker and extractor, and `pap/staff/permissions.py` lists what each one may do. Admin and editor must also use an authenticator app (TOTP).

Before you start the API, set these values in `.env` (see `.env.example`):

- `PAP_JWT_SIGNING_KEY`: at least 32 random characters, different from `DJANGO_SECRET_KEY`. Generate one with `python -c "import secrets; print(secrets.token_urlsafe(48))"`.
- `PAP_MFA_KEY`: the key that encrypts the authenticator secrets. Generate one with `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`. If you lose it, every person has to set up their authenticator again.
- `PAP_AUTH_ALLOWED_ORIGINS`: the console's origins, separated by commas. `*` is not accepted.
- `PAP_STAFF_ALLOWED_ORIGINS` and `PAP_UPLOAD_ALLOWED_ORIGINS`: the console's origins again, for the other staff addresses. `*` is ignored.
- `POSTGRES_IMPORTER_USER` and `POSTGRES_IMPORTER_PASSWORD`: the staff API's database login, `staff_edit` (alter `0027`). It can add records but can't change the history or the tables. Never use the database manager's login. The database manager sets its password once with `ALTER ROLE staff_edit LOGIN PASSWORD '...'`. A new table that the staff API uses needs a grant to `staff_edit` in its own alter.

If a key is missing, every staff address answers 503. To apply sign-in to an existing database, run alter `database/alters/0020_staff_sign_in.sql` first.

Create the first admin. The command asks for the password twice and makes the account a national admin who must change the password at first sign-in.

```sh
docker compose exec web python manage.py create_admin --username <name> --display-name "<Full name>" --email <address>
```

The email is stored only as its SHA-256 hash, and people can sign in with it or with the username. The frontend contract is the "Signing in" section of `api-staff-edits-frontend.md` in the workspace.

## Licence

The code is under the [MIT licence](LICENSE). The licence covers the code only. The data has its own terms: each source record carries its licence, and the licence for open data releases is not chosen yet.
