# jamulus-recorder-dashboard

A small web app to control recording on one or more Jamulus servers, browse and manage
past recording sessions, and download the audio (plus the REAPER/Audacity project files
Jamulus generates alongside it) for import into a DAW.

![Dashboard screenshot](docs/dashboard-screenshot.png)

## Features

- Start / stop / restart recording per instance via Jamulus's JSON-RPC API
- Live dashboard: recording status and disk space for every configured instance, auto-refreshing
- Browse sessions per instance: track count, approximate duration, total size
- Download an individual file, or a whole session as an on-the-fly zip (audio + `.rpp` + `.lof`)
- Delete individual files or whole sessions
- Single-user login with bcrypt-hashed password, two-tier lockout (temporary, then
  permanent) after repeated failed attempts, optional email alerts on lockout
- Dark/light theme, following your OS preference by default with a manual override

## DAW import

- **Cakewalk/Sonar**: unzip a session and drag all the per-client `.wav` files onto the
  timeline at position 0 -- Jamulus records them time-aligned from the start of the
  session, so they'll line up automatically.
- **REAPER**: open the included `.rpp` file directly; it already references the
  session's audio files.
- **Audacity**: open the included `.lof` file directly.

## Local development

```
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp config.example.yaml config.yaml
# fill in config.yaml with local/test values

.venv/bin/python -m app.admin reset-password   # sets the initial password

LOG_LEVEL=DEBUG .venv/bin/uvicorn app.main:app --reload
```

Without a real Jamulus server nearby, the dashboard will show each instance as
unreachable -- that's expected. To exercise the session-browsing, download, and delete
features locally, point an instance's `recording_dir` in `config.yaml` at a folder
containing a few fake session subfolders with dummy `.wav`/`.rpp`/`.lof` files.

Set `LOG_LEVEL=DEBUG` for verbose logging of every JSON-RPC call (secrets redacted),
filesystem operation, and login attempt.

## Deployment

See [`deploy/install.md`](deploy/install.md) for the full server-side setup: enabling
Jamulus's JSON-RPC API, creating the recording directories, generating a self-signed TLS
certificate, and installing the app as a systemd service behind nginx.

## License

AGPL-3.0. See [`LICENSE`](LICENSE).
