# Deploying jamulus-recorder-dashboard

This guide covers a typical deployment on an Ubuntu/Debian server, running a Jamulus headless
server instance with jamulus-recorder-dashboard installed alongside it to control
recording and browse sessions.

It assumes:

- Ubuntu 22.04+ or Debian 12+, with SSH access and `sudo`.
- A Jamulus headless server already running, or that you're happy to set up fresh
  (covered in step 1).
- You're comfortable adjusting paths/ports/usernames below to fit your own setup --
  none of the specific values here are mandatory, they're just consistent examples.

## 1. Install and configure the Jamulus headless server

If Jamulus is already installed and running as a systemd service, skip to
["Enable the JSON-RPC API"](#enable-the-json-rpc-api) below -- you mainly need its
JSON-RPC port/secret and recording directory.

### Install

Debian/Ubuntu packages are published on the
[Jamulus releases page](https://github.com/jamulussoftware/jamulus/releases); grab the
`.deb` for your architecture and install it, or build from source per
[COMPILING.md](https://github.com/jamulussoftware/jamulus/blob/main/COMPILING.md). The
package installs a `jamulus` system user and a systemd unit, `jamulus-headless.service`,
with a hardcoded `ExecStart`.

Double check recording isn't accidentally disabled -- `--norecord` should NOT be present
anywhere in `ExecStart`, or Jamulus will silently refuse to record regardless of what
jamulus-recorder-dashboard tells it to do.

### Enable the JSON-RPC API

jamulus-recorder-dashboard talks to Jamulus over its JSON-RPC API, which is off by
default. Pick a local port and generate an auth secret for it:

```
sudo mkdir -p /etc/jamulus
sudo sh -c 'openssl rand -hex 32 > /etc/jamulus/jamulus.secret'
sudo chown jamulus:jamulus /etc/jamulus/jamulus.secret
sudo chmod 600 /etc/jamulus/jamulus.secret
```

Add the JSON-RPC flags to `ExecStart`:

```
sudo systemctl edit --full jamulus-headless.service
```

```ini
ExecStart=/usr/bin/jamulus-headless -s -n ... --jsonrpcport 9911 --jsonrpcsecretfile /etc/jamulus/jamulus.secret
```

(keep whatever other flags were already there -- just append the two JSON-RPC ones)

Restart the instance -- this drops any live session, so pick a quiet time:

```
sudo systemctl daemon-reload
sudo systemctl restart jamulus-headless.service
```

Verify the JSON-RPC port answers locally. It's a raw newline-delimited TCP JSON-RPC 2.0
endpoint, not HTTP -- `nc` and a pasted request line is the simplest check:

```
echo '{"jsonrpc":"2.0","method":"jamulus/apiAuth","params":{"secret":"<contents of jamulus.secret>"},"id":1}' | nc -q1 127.0.0.1 9911
```

A successful response confirms the port, secret, and auth method all line up. Note that
the JSON-RPC auth method is `jamulus/apiAuth` (not `apiAuthentication`, despite older
references online), and every JSON-RPC call needs an explicit `"params": {}`, even
argument-less ones -- confirm against the version of Jamulus you're running by checking
[`docs/JSON-RPC.md`](https://github.com/jamulussoftware/jamulus/blob/main/docs/JSON-RPC.md)
in the Jamulus source tree if anything doesn't match.

Leave the JSON-RPC port closed to the internet -- it only needs to be reachable from
`127.0.0.1`, which is the default bind and doesn't need a firewall rule to enforce.

## 2. Create the recording directory and app user

jamulus-recorder-dashboard runs as its own unprivileged system user, and needs write
access to a recording directory (which it also tells Jamulus to use, via JSON-RPC,
before each recording starts -- Jamulus's own `-R`/`--recorddir` flag is not needed and
should be left unset so the two don't fight over it).

```
sudo useradd --system --no-create-home --shell /usr/sbin/nologin jamrecorder
sudo usermod -aG jamrecorder jamulus     # lets Jamulus's writes land in a jamrecorder-readable group
sudo mkdir -p /srv/jamulus-recorder-dashboard
sudo chown -R jamulus:jamrecorder /srv/jamulus-recorder-dashboard
sudo chmod -R 2770 /srv/jamulus-recorder-dashboard
```

The `2` in `2770` is the setgid bit -- it makes new files/directories Jamulus creates
inside inherit the `jamrecorder` group, so the app can read (and delete) them later.

Check whether Jamulus's systemd unit sets a `UMask=` line:

```
systemctl cat jamulus-headless.service | grep UMask
```

If that prints nothing, systemd is using its own default of `0022`, which will make
Jamulus create session files the `jamrecorder` group can read but not write -- breaking
session deletion from the app later. Fix it by adding a permissive `UMask=` under
`[Service]`, the same way you edited `ExecStart` above:

```
sudo systemctl edit --full jamulus-headless.service
```

```ini
[Service]
UMask=0002
```

Then apply it:

```
sudo systemctl daemon-reload
sudo systemctl restart jamulus-headless.service
```

## 3. Set up TLS

You need a certificate for the app's HTTPS endpoint. If the server has a real hostname
with public DNS, use [Let's Encrypt](https://letsencrypt.org/) via `certbot` instead of
the self-signed cert below -- browsers will trust it automatically.

For an IP-only setup without a domain, a self-signed cert works, but requires a
`subjectAltName` matching the IP -- Chromium-based browsers (Chrome, Edge) have ignored
the `CN` field for hostname matching since 2017 and will show "Not secure" without a
matching SAN, regardless of whether the cert is otherwise trusted:

```
sudo mkdir -p /etc/jamulus-recorder-dashboard/tls
sudo openssl req -x509 -nodes -newkey rsa:4096 \
  -keyout /etc/jamulus-recorder-dashboard/tls/privkey.pem \
  -out /etc/jamulus-recorder-dashboard/tls/fullchain.pem \
  -days 3650 -subj "/CN=jamulus-recorder-dashboard" \
  -addext "subjectAltName=IP:<YOUR_SERVER_IP>"
```

Note the certificate's fingerprint so you have something to compare against (e.g. over
SSH) the first time you connect from a browser:

```
openssl x509 -in /etc/jamulus-recorder-dashboard/tls/fullchain.pem -noout -fingerprint -sha256
```

## 4. Deploy the app

Download the release tarball from the project's GitHub Releases page and copy it to the
server (adjust the destination user/host):

```
scp jamulus-recorder-dashboard-*.tar.gz <user>@<host>:
```

On the server:

```
sudo mkdir -p /opt/jamulus-recorder-dashboard
sudo chown $USER /opt/jamulus-recorder-dashboard
tar xzf jamulus-recorder-dashboard-*.tar.gz --strip-components=1 -C /opt/jamulus-recorder-dashboard

cd /opt/jamulus-recorder-dashboard
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

cp config.example.yaml config.yaml
```

Edit `config.yaml`:
- `session_secret` -- generate with `python3 -c "import secrets; print(secrets.token_hex(32))"`
- the instance's `jsonrpc_port` / `jsonrpc_secret_file` / `recording_dir` from steps 1-2
- `disk_space` thresholds -- the free-space levels at which the dashboard's disk usage
  indicator turns amber/red
- `smtp` settings, if you want email alerts when the app's login lockout (5 wrong
  passwords in a row temporarily locks out further attempts) triggers
- `lockout.soft_lock_minutes` / `lockout.escalation_window_minutes` if you want different
  lockout timing than the defaults (15 and 60) -- referenced later in step 6

```
sudo chown -R jamrecorder:jamrecorder /opt/jamulus-recorder-dashboard/app/data

sudo -u jamrecorder .venv/bin/python -m app.admin reset-password
```

That last command sets your real login password -- the app has no usable password until
you run it. It must run as `jamrecorder` (not your own user), since that's who owns
`app/data`; you'll need the same command again later if you ever need to clear a hard
lockout.

Install the systemd service:

```
sudo cp deploy/jamulus-recorder-dashboard.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now jamulus-recorder-dashboard
sudo systemctl status jamulus-recorder-dashboard
```

Set up nginx as a TLS-terminating reverse proxy. Pick a port for the app to be reachable
on externally -- avoid anything already in use by other services on the box:

```
cp deploy/nginx.conf.example deploy/nginx.conf
# edit deploy/nginx.conf: replace <APP_PORT> with your chosen port and confirm the
# TLS paths from step 3
sudo cp deploy/nginx.conf /etc/nginx/sites-available/jamulus-recorder-dashboard
sudo ln -s /etc/nginx/sites-available/jamulus-recorder-dashboard /etc/nginx/sites-enabled/
sudo nginx -t && sudo systemctl reload nginx
```

## 5. Open the port

In your server's firewall (`ufw`, a cloud provider's security group/firewall console,
etc.), open your chosen app port (TCP) plus the Jamulus instance's UDP port. Leave the
JSON-RPC port closed to the internet, per step 1.

## 6. Verify end-to-end

- Browse to `https://<server-ip-or-host>:<APP_PORT>`, accept/verify the TLS certificate,
  and log in with the password set in step 4.
- The dashboard should show the configured instance's recorder status and disk space,
  auto-refreshing every few seconds.
- Start a recording from the dashboard, confirm a session folder appears under the
  sessions page once you stop it.
- Download a session as a zip and unzip it -- the per-client WAVs should be time-aligned
  when dragged onto a DAW timeline at position 0. REAPER/Audacity users can instead open
  the included `.rpp`/`.lof` file directly.
- Try 5 wrong passwords in a row and confirm the soft lockout kicks in and clears itself
  after `soft_lock_minutes`; trigger it a second time within `escalation_window_minutes`
  and confirm it escalates to a hard lock requiring
  `sudo -u jamrecorder .venv/bin/python -m app.admin reset-password` to clear.
- If SMTP is enabled, confirm a lockout email arrives for both the soft and hard lock
  transitions.
