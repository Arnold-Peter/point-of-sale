# Noddy Store POS

A point-of-sale app for one shop with branches: sales, stock, customers, expenses, staff, and reports. The clock is East Africa Time (Tanzania).

## What you need

[Docker Desktop](https://www.docker.com/products/docker-desktop/) (or Docker Engine plus the Compose plugin). Nothing else has to be installed.

## Start the shop

```bash
git clone https://github.com/Arnold-Peter/point-of-sale.git
cd point-of-sale
cp .env.example .env
docker compose up --build
```

When the log says the database is ready, open [http://localhost:5001](http://localhost:5001).

Sign in with:

- Username: `admin`
- Password: `admin123`

The app then asks you to choose a new password. Do that before anyone else uses the register.

The first start also creates a branch named **Main Branch** in Dar es Salaam.

## Stop and start again

```bash
docker compose down          # stop; shop data is kept
docker compose up --build    # start again
```

`docker compose down -v` deletes the database volume. The next start is a blank shop and creates `admin` / `admin123` again.

## Passwords in `.env`

| Variable | Default | What it is |
|---|---|---|
| `MYSQL_DATABASE` | `noddy_store` | Database name |
| `MYSQL_USER` | `noddy` | App database user |
| `MYSQL_PASSWORD` | `noddy` | That user's password |
| `MYSQL_ROOT_PASSWORD` | `noddy-root` | MySQL root password |
| `SECRET_KEY` | `change-me-before-any-real-shop` | Signs the login cookie |

Change these in `.env` before the shop is reachable from another computer. MySQL reads `MYSQL_PASSWORD` and `MYSQL_ROOT_PASSWORD` only while the data volume is empty. If you change them later, either update the passwords inside MySQL or wipe the volume with `docker compose down -v` and start again.

Leave `SECRET_KEY` the same across restarts. A new value signs everyone out.

## Email codes

New accounts and password resets send a 6-digit code. Until Gmail, Brevo, or SMTP is filled in `.env`, that code is printed in the `docker compose` log under `[EMAIL NOT CONFIGURED]`. The seeded `admin` user does not need a code.

## Run without Docker

Use Python 3.12 and MySQL 8. Create the database and user yourself, then:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Set `MYSQL_HOST` (for example `127.0.0.1`) in `.env` or in the environment, then:

```bash
set -a && source .env && set +a
python app.py
```

The app listens on port **5001**, or on `PORT` if that variable is set. On startup it creates the tables and, if the database is empty, the same `admin` / `admin123` user.

## Tests

```bash
python -m unittest tests.test_gaps
```

These tests do not need MySQL.
