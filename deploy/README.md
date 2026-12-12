# Server setup

Scripts for the demo server (Debian / Ubuntu). Run them from the repo checkout on the server.

## Database

Admin login and the admin dashboard (#204, #205) keep users, sessions, invites and the audit
log in PostgreSQL. Jobs and clips stay in `STORAGE_DIR` as before. Without `DATABASE_URL`
the API falls back to SQLite in `STORAGE_DIR/offbeat.db`, which is fine locally and in tests.

### Install

```bash
cd <checkout>          # the folder the server runs from, with its .env
git pull
sudo deploy/install-db.sh
```

What it does:
- installs PostgreSQL if needed and starts it (listening on localhost only);
- creates the `offbeat` role and the `offbeat` database;
- writes `DATABASE_URL` and `ADMIN_INVITE_CODE` to `<checkout>/.env` (mode 600). Secrets are never printed.

Running it again changes nothing. It keeps the password that is already in `.env` and only
sets a new one if that password no longer works. Options: `--env-file PATH`, `--db NAME`,
`--user NAME`.

Then restart the API so it reads the new `.env`. With auto-update on, the next update
restarts it anyway.

### Check

```bash
sudo -u postgres psql -c '\l offbeat'        # the database exists
pg_isready -h 127.0.0.1                      # the server answers
grep -c '^DATABASE_URL=' .env                # 1
```

### First admin

1. Read the invite code on the server with `grep ADMIN_INVITE_CODE .env`.
2. Open `/admin/register` and register with that code.
3. Create further admins from the dashboard (Users → invite).

Once the backend is in, `uv run --directory api python -m offbeat_api.admin create-admin --email ...`
does the same from the shell.

### Backup and restore

```bash
# backup (custom format, compressed)
sudo -u postgres pg_dump -Fc offbeat > offbeat-$(date +%F).dump

# restore into an empty database
sudo -u postgres pg_restore --clean --if-exists -d offbeat offbeat-2026-12-13.dump
```

A nightly backup, kept for 14 days (add with `sudo crontab -e`):
```
15 3 * * * mkdir -p /var/backups/offbeat && sudo -u postgres pg_dump -Fc offbeat > /var/backups/offbeat/offbeat-$(date +\%F).dump && find /var/backups/offbeat -name '*.dump' -mtime +14 -delete
```
