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

## Run tests

Create `pap_test` from `template0` and load `database/dev.sql`, then `database/seeds/bootstrap.sql`, through the PostgreSQL GUI. Run the checks from the dev container.

```sh
docker compose exec -e DJANGO_SETTINGS_MODULE=config.settings.test web pytest
docker compose exec web ruff check .
docker compose exec web mypy .
```
