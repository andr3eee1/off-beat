#!/usr/bin/env bash
# Install PostgreSQL on the server and set up the Off Beat database.
#
#   sudo deploy/install-db.sh [--env-file PATH] [--db NAME] [--user NAME]
#
# - Installs PostgreSQL (Debian / Ubuntu) if it is not there and starts it.
# - Creates a login role and a database it owns. PostgreSQL keeps listening on
#   localhost only, so the database is never reachable from the internet.
# - Writes DATABASE_URL (and ADMIN_INVITE_CODE, for the first admin) to the repo's
#   .env, mode 600, owned by whoever owns the checkout. Secrets are never printed
#   and never passed on a command line.
# - Safe to run again: an existing role, database and working password are kept.
#
# Then restart the API so it reads the new .env.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE="$ROOT/.env"
DB_NAME="offbeat"
DB_USER="offbeat"
DB_HOST="127.0.0.1"
DB_PORT="5432"

die() { echo "install-db: $*" >&2; exit 1; }
say() { echo "install-db: $*"; }

while [ $# -gt 0 ]; do
  case "$1" in
    --env-file) ENV_FILE="${2:?--env-file needs a path}"; shift 2 ;;
    --db) DB_NAME="${2:?--db needs a name}"; shift 2 ;;
    --user) DB_USER="${2:?--user needs a name}"; shift 2 ;;
    -h|--help) sed -n '2,15p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) die "unknown option $1 (see --help)" ;;
  esac
done

[ "$(id -u)" -eq 0 ] || die "run it as root: sudo $0"
for name in "$DB_NAME" "$DB_USER"; do
  [[ "$name" =~ ^[a-z_][a-z0-9_]{0,62}$ ]] || die "bad name '$name': use lower-case letters, digits and _"
done

# --- 1. PostgreSQL installed and running -------------------------------------
# shellcheck source=/dev/null
. /etc/os-release 2>/dev/null || true
case " ${ID:-} ${ID_LIKE:-} " in
  *" debian "*|*" ubuntu "*) ;;
  *) die "only Debian / Ubuntu are supported (found '${ID:-unknown}'); install PostgreSQL by hand, then run this again" ;;
esac

if ! command -v pg_isready >/dev/null 2>&1 || ! ls /usr/lib/postgresql/*/bin/postgres >/dev/null 2>&1; then
  say "installing PostgreSQL (apt)..."
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -qq
  apt-get install -y -qq postgresql >/dev/null
fi

if [ -d /run/systemd/system ]; then
  systemctl enable --now postgresql >/dev/null 2>&1 || systemctl start postgresql
else  # containers without systemd
  service postgresql start >/dev/null
fi

for _ in $(seq 1 30); do
  pg_isready -q -h "$DB_HOST" -p "$DB_PORT" && break
  sleep 1
done
pg_isready -q -h "$DB_HOST" -p "$DB_PORT" || die "PostgreSQL does not answer on $DB_HOST:$DB_PORT"

as_postgres() { runuser -u postgres -- psql -X -q -v ON_ERROR_STOP=1 "$@"; }
sql_value() { as_postgres -tA -c "$1"; }

listen="$(sql_value "SHOW listen_addresses")"
case "$listen" in
  localhost|127.0.0.1|"127.0.0.1,::1"|"localhost,::1"|"::1,127.0.0.1") ;;
  *) say "WARNING: PostgreSQL listens on '$listen', not only localhost. Check postgresql.conf and your firewall." ;;
esac

# --- 2. Password: keep a working one from .env, else make a new one -----------
new_secret() { # $1 = bytes; hex only, so it is safe in URLs and SQL quotes
  if command -v openssl >/dev/null 2>&1; then openssl rand -hex "$1"
  else head -c "$1" /dev/urandom | od -An -tx1 | tr -d ' \n'; fi
}

env_get() { # value of KEY in the env file, without quotes
  [ -f "$ENV_FILE" ] || return 0
  sed -n "s/^[[:space:]]*$1[[:space:]]*=[[:space:]]*//p" "$ENV_FILE" | tail -n 1 | sed "s/^[\"']//; s/[\"']$//"
}

password_works() { # $1 = password
  PGPASSWORD="$1" PGCONNECT_TIMEOUT=5 psql -X -q -h "$DB_HOST" -p "$DB_PORT" -U "$DB_USER" -d "$DB_NAME" \
    -tAc "SELECT 1" >/dev/null 2>&1
}

old_url="$(env_get DATABASE_URL)"
old_pw=""
if [[ "$old_url" =~ ^postgresql(\+[a-z0-9]+)?://${DB_USER}:([0-9a-f]+)@ ]]; then
  old_pw="${BASH_REMATCH[2]}"
fi

role_exists="$(sql_value "SELECT 1 FROM pg_roles WHERE rolname = '$DB_USER'")"
db_exists="$(sql_value "SELECT 1 FROM pg_database WHERE datname = '$DB_NAME'")"

PW="${old_pw:-$(new_secret 24)}"
if [ "$role_exists" != "1" ]; then
  say "creating role $DB_USER"
  # The password goes in on stdin, never on the command line.
  printf "\\\\set pw '%s'\nCREATE ROLE %s LOGIN PASSWORD :'pw';\n" "$PW" "$DB_USER" | as_postgres
fi

if [ "$db_exists" != "1" ]; then
  say "creating database $DB_NAME"
  as_postgres -c "CREATE DATABASE $DB_NAME OWNER $DB_USER ENCODING 'UTF8' TEMPLATE template0"
  as_postgres -c "REVOKE ALL ON DATABASE $DB_NAME FROM PUBLIC"
fi

if ! password_works "$PW"; then
  # The role existed with a password we do not have (or .env was lost): set a new one.
  [ "$role_exists" = "1" ] && say "role $DB_USER exists but .env has no working password for it: setting a new one"
  PW="$(new_secret 24)"
  printf "\\\\set pw '%s'\nALTER ROLE %s WITH LOGIN PASSWORD :'pw';\n" "$PW" "$DB_USER" | as_postgres
  password_works "$PW" || die "cannot log in as $DB_USER on $DB_HOST:$DB_PORT; check pg_hba.conf allows scram-sha-256 for host connections"
fi

# --- 3. Write .env -------------------------------------------------------------
owner="$(stat -c %U "$ROOT")"
touch "$ENV_FILE"
chmod 600 "$ENV_FILE"

env_set() { # KEY VALUE: replace the line if KEY is there, else append
  local tmp
  tmp="$(mktemp "$ENV_FILE.XXXXXX")"
  awk -v k="$1" -v v="$2" '
    BEGIN { done = 0 }
    $0 ~ "^[[:space:]]*" k "[[:space:]]*=" { if (!done) print k "=" v; done = 1; next }
    { print }
    END { if (!done) print k "=" v }
  ' "$ENV_FILE" > "$tmp"
  chmod 600 "$tmp"
  mv "$tmp" "$ENV_FILE"
}

URL="postgresql+psycopg://${DB_USER}:${PW}@${DB_HOST}:${DB_PORT}/${DB_NAME}"
if [ "$old_url" != "$URL" ]; then
  env_set DATABASE_URL "$URL"
  say "DATABASE_URL written to $ENV_FILE"
else
  say "DATABASE_URL in $ENV_FILE already up to date"
fi

if [ -z "$(env_get ADMIN_INVITE_CODE)" ]; then
  env_set ADMIN_INVITE_CODE "$(new_secret 12)"
  say "ADMIN_INVITE_CODE written to $ENV_FILE (read it with: grep ADMIN_INVITE_CODE $ENV_FILE)"
fi

chown "$owner": "$ENV_FILE" 2>/dev/null || true

version="$(sql_value "SHOW server_version" | cut -d' ' -f1)"
say "done: PostgreSQL $version on $DB_HOST:$DB_PORT, database $DB_NAME owned by $DB_USER."
say "restart the API so it reads the new .env."
