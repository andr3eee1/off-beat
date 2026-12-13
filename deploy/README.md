# Server setup

Scripts for the demo server (Debian / Ubuntu). Run them from the repo checkout on the server.

## Running the server

The checkout lives in `/opt/off-beat` and is run by systemd:

| Unit | What it does |
|---|---|
| `offbeat.service` | The whole app: API and web together (`offbeat_api.demo`). Restart this one. |
| `offbeat-autoupdate.timer` | Every 5 minutes, checks GitHub `main` for a new commit. |
| `offbeat-autoupdate.service` | The update job the timer starts: pulls `main` and restarts `offbeat`. It shows `inactive (dead)` between runs, which is normal. |

The log of a good update ends with `[offbeat-autoupdate] now running <commit>`. Just before it, pnpm prints
`ELIFECYCLE Command failed`: that is the old web server being stopped, not an error.

### Restart and check

```bash
sudo systemctl restart offbeat                # restart API + web (reinstalls and rebuilds, 1-2 min)
journalctl -u offbeat -f                      # follow the log, Ctrl+C stops following only
systemctl status offbeat                      # running? since when?
curl -s http://<server>/backend/health        # the API answers
```

Restart after changing `.env` (for example after `install-db.sh`): the app only reads it at start.

### Updates

```bash
sudo systemctl start offbeat-autoupdate       # update now instead of waiting up to 5 min
journalctl -u offbeat-autoupdate -n 30        # what the last update did
systemctl list-timers offbeat-autoupdate      # when the next check runs
sudo systemctl stop offbeat-autoupdate.timer  # pause auto-update
sudo systemctl start offbeat-autoupdate.timer # resume it
```

**Before a live demo, pause auto-update**, so a merge to `main` cannot restart the server
in the middle of the pitch. Resume it afterwards.

### Git in /opt/off-beat

The checkout belongs to the user the service runs as, not to your login, so a plain
`git pull` fails with `detected dubious ownership`. Do not add a `safe.directory` exception;
run git as the owner instead:

```bash
cd /opt/off-beat
sudo -u "$(stat -c %U .)" git log --oneline -1   # which commit is checked out
sudo -u "$(stat -c %U .)" git pull               # only if you need it before the next auto-update
```

Never `sudo git pull` as root (unless root owns the checkout): it leaves files owned by root,
and the next auto-update fails.

## Database

Admin login and the admin dashboard (#204, #205) keep users, sessions, invites and the audit
log in PostgreSQL. Jobs and clips stay in `STORAGE_DIR` as before. Without `DATABASE_URL`
the API falls back to SQLite in `STORAGE_DIR/offbeat.db`, which is fine locally and in tests.

### Install

```bash
cd /opt/off-beat                    # the checkout the server runs from, with its .env
sudo -u "$(stat -c %U .)" git pull  # or wait for auto-update
sudo deploy/install-db.sh
sudo systemctl restart offbeat      # so the app reads the new .env
```

What it does:
- installs PostgreSQL if needed and starts it (listening on localhost only);
- creates the `offbeat` role and the `offbeat` database;
- writes `DATABASE_URL` and `ADMIN_INVITE_CODE` to `<checkout>/.env` (mode 600). Secrets are never printed.

Running it again changes nothing. It keeps the password that is already in `.env` and only
sets a new one if that password no longer works. Options: `--env-file PATH`, `--db NAME`,
`--user NAME`.

### Check

```bash
sudo -u postgres psql -c '\l offbeat'        # the database exists
pg_isready -h 127.0.0.1                      # the server answers
grep -c '^DATABASE_URL=' .env                # 1
```

### First admin

Accounts are for everyone: anyone can register at `/register` and gets a regular account.
An admin is an account with the `admin` role. Admins find the **Admin dashboard** in the
account menu and on `/account`. The bootstrap code makes the first one:

1. On the server, read the code: `grep ADMIN_INVITE_CODE /opt/off-beat/.env`
   (written by `install-db.sh`).
2. Open `http://<server>/register` and click **I have an invite**. Fill in email, name,
   password, and the code in **Admin invite code**. Without a code, or with a wrong one, you do
   not get an admin: a wrong code is refused, an empty one makes a regular account.
3. The code works only while there is no admin. After that, make more admins from the
   dashboard: **Users**, then either change an existing user's role, or create an
   **Admin invite** and send its link (`/register?code=...`).

From the shell (they read `.env` themselves, so they use the same database as the site). Run them
as the checkout's owner, like git:

```bash
cd /opt/off-beat
O="$(stat -c %U .)"
UV="$(sudo -u "$O" bash -lc 'command -v uv')"   # full path: sudo drops ~/.local/bin from PATH
echo "uv: ${UV:-NOT FOUND}"
sudo -u "$O" "$UV" run --directory api python -m offbeat_api.admin create-admin --email you@example.com    # asks for a password
sudo -u "$O" "$UV" run --directory api python -m offbeat_api.admin set-role --email you@example.com --role admin   # or --role user
sudo -u "$O" "$UV" run --directory api python -m offbeat_api.admin reset-password --email you@example.com  # also logs them out everywhere
```

A plain `sudo -u "$O" uv ...` fails with `sudo: uv: command not found`. `sudo` replaces PATH
with its own short `secure_path`, and `uv` lives in the user's `~/.local/bin`, which is not on it.
If `uv: NOT FOUND` is printed, take the path the service uses and set it by hand:

```bash
systemctl cat offbeat | grep -E 'ExecStart|PATH'          # shows the uv (or the script) the service runs
ls -l /root/.local/bin/uv /home/*/.local/bin/uv 2>/dev/null  # the usual places
UV=/root/.local/bin/uv                                     # for example
```

Locked out (no admin can log in, and the code is used up)? `create-admin` or `set-role`
from the shell always works.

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

## Demo ad for SyncScout

SyncScout syncs the matched song to the brand's ad. For the demo, make a sample ad for an
invented brand ("DEMO LAGER"), with no footage we would need rights for:

```bash
deploy/demo-ad.sh demo-ad.mp4      # needs ffmpeg and a system font (fonts-dejavu-core)
```

It is 30 s, 1920x1080, with scene cuts at 6, 12 and 18 s; the one at 18 s (dark sea to the
bright logo) is the biggest, so the drop of the matched song lands on the logo reveal.
Upload it under **3 Ad video** in the Brand match tab. Make it on the demo machine; media files
are never committed.
