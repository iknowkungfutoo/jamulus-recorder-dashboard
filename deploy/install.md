# Deploying jamulus-recorder

Written for the Lightsail box described in planning: Ubuntu 24.04, SSH as `ubuntu` with
passwordless sudo, existing Jamulus systemd template `jamulus-headless@.service` with
per-instance env files `/etc/jamulus_public.conf` / `/etc/jamulus_private.conf`, both
Jamulus processes running as user `jamulus` group `www-data`.

## 1. Enable the JSON-RPC API on both Jamulus instances

For each of `/etc/jamulus_public.conf` and `/etc/jamulus_private.conf`, add a line
(adjust ports/paths, keep the two instances' secrets and ports different):

```
JSONRPC=--jsonrpcport 9911 --jsonrpcsecretfile /etc/jamulus/public.secret
```
(use `9912` and `/etc/jamulus/private.secret` for the private instance)

Generate each secret file:
```
sudo mkdir -p /etc/jamulus
sudo sh -c 'openssl rand -hex 32 > /etc/jamulus/public.secret'
sudo sh -c 'openssl rand -hex 32 > /etc/jamulus/private.secret'
sudo chown jamulus:jamulus /etc/jamulus/*.secret
sudo chmod 600 /etc/jamulus/*.secret
```

Edit the shared unit template so `${JSONRPC}` is appended to `ExecStart`:
```
sudo systemctl edit --full jamulus-headless@.service
# add ${JSONRPC} to the end of the ExecStart line
```

Restart both instances (this interrupts any live session — pick a quiet time):
```
sudo systemctl daemon-reload
sudo systemctl restart jamulus-headless@jamulus_public.conf.service
sudo systemctl restart jamulus-headless@jamulus_private.conf.service
```

Verify each JSON-RPC port answers locally (it's a raw newline-delimited TCP JSON-RPC 2.0
endpoint, not HTTP -- `nc 127.0.0.1 9911` and paste a request line is the simplest check):
```
echo '{"jsonrpc":"2.0","method":"jamulus/apiAuthentication","params":{"secret":"<contents of public.secret>"},"id":1}' | nc -q1 127.0.0.1 9911
```

## 2. Create the new recording directories and app user

```
sudo useradd --system --no-create-home --shell /usr/sbin/nologin jamrecorder
sudo usermod -aG jamrecorder jamulus     # lets Jamulus's writes land in a jamrecorder-readable group
sudo mkdir -p /home/jamulus/jamulus-recorder/public /home/jamulus/jamulus-recorder/private
sudo chown -R jamulus:jamrecorder /home/jamulus/jamulus-recorder
sudo chmod -R 2770 /home/jamulus/jamulus-recorder
```

These are new, separate from the legacy recording paths already in use by the old PHP
tool -- do not point Jamulus's own `-R` flag at them; the new app sets the recording
directory itself via JSON-RPC before each recording starts.

## 3. Generate a self-signed TLS certificate

Replace `<BOX_IP>` with the actual IP you'll connect to. The `-addext subjectAltName`
is required, not optional -- Chromium-based browsers (Chrome, Edge) have ignored the
`CN` field for hostname matching since 2017 and need a matching SAN, or they'll show
"Not secure" regardless of whether the cert is otherwise trusted.

```
sudo mkdir -p /etc/jamulus-recorder/tls
sudo openssl req -x509 -nodes -newkey rsa:4096 \
  -keyout /etc/jamulus-recorder/tls/privkey.pem \
  -out /etc/jamulus-recorder/tls/fullchain.pem \
  -days 3650 -subj "/CN=jamulus-recorder" \
  -addext "subjectAltName=IP:<BOX_IP>"
```

Note the certificate fingerprint for later verification:
```
openssl x509 -in /etc/jamulus-recorder/tls/fullchain.pem -noout -fingerprint -sha256
```
The first time you connect from a browser, compare this fingerprint against what the
browser shows before trusting the warning -- this is what protects you from someone else
on the network path presenting their own cert.

## 4. Deploy the app

```
sudo mkdir -p /opt/jamulus-recorder
sudo chown $USER /opt/jamulus-recorder
scp -i yourkey.pem -r app requirements.txt config.example.yaml deploy README.md <user>@<ip>:/opt/jamulus-recorder/
```

On the box:
```
cd /opt/jamulus-recorder
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

cp config.example.yaml config.yaml
# edit config.yaml: session_secret (python3 -c "import secrets; print(secrets.token_hex(32))"),
# the two instances' jsonrpc ports/secret file paths/recording dirs from steps 1-2,
# disk thresholds, SMTP.

sudo chown -R jamrecorder:jamrecorder /opt/jamulus-recorder/app/data

sudo -u jamrecorder .venv/bin/python -m app.admin reset-password
# sets your real password -- the app has no usable password until you run this.
# Must run as jamrecorder (not your own user) since that's who owns app/data --
# this also applies later if you ever need to clear a hard lockout.
```

Pick a non-default port for the app to be reachable on externally -- don't reuse `8443`
or any number from these docs, choose your own and keep it out of git
(see `deploy/nginx.conf`, gitignored).

```
sudo cp deploy/jamulus-recorder.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now jamulus-recorder
sudo systemctl status jamulus-recorder
```

```
cp deploy/nginx.conf.example deploy/nginx.conf
# edit deploy/nginx.conf: replace <APP_PORT> with your chosen port and confirm the
# TLS paths from step 3
sudo cp deploy/nginx.conf /etc/nginx/sites-available/jamulus-recorder
sudo ln -s /etc/nginx/sites-available/jamulus-recorder /etc/nginx/sites-enabled/
sudo nginx -t && sudo systemctl reload nginx
```

## 5. Open the port

In the Lightsail firewall (or security group), open your chosen app port (TCP) plus the
two existing Jamulus UDP ports (already open if the instances are already reachable).
Leave the JSON-RPC ports (9911/9912) closed to the internet -- they only need to be
reachable from `127.0.0.1`, which is already the default bind.

## 6. Verify end-to-end

- Browse to `https://<box-ip>:<APP_PORT>`, accept the self-signed cert (after checking
  its fingerprint), log in with the password set in step 4.
- Dashboard should show both instances' recorder status and disk space, auto-updating
  every ~12s.
- Start a recording on one instance from the dashboard, confirm a session folder appears
  under its sessions page once you stop it.
- Download a session as a zip and unzip it; the per-client WAVs should be time-aligned
  when dragged onto a DAW timeline at position 0. REAPER/Audacity users can instead open
  the included `.rpp`/`.lof` file directly.
- Try 5 wrong passwords in a row, confirm the soft lock kicks in and clears itself after
  `soft_lock_minutes`; trigger it a second time within `escalation_window_minutes` and
  confirm it escalates to a hard lock requiring
  `sudo -u jamrecorder .venv/bin/python -m app.admin reset-password` to clear.
- If SMTP is enabled, confirm a lockout email arrives for both the soft and hard lock
  transitions.

## 7. Decommission the legacy tool (later, once you're confident in the new app)

The existing `jamulus-server-remote` PHP tool on Apache:80 is untouched by any of the
above and can keep running in parallel until you're ready to cut over. When ready:
disable its Apache site, but leave the rest of Apache (the unrelated `BanThemAllToHell`
PHP pages) alone.
