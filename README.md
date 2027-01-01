# zplly

`zplly` is a small, self-hosted REST server that renders ZPL templates and
prints the result on a locally attached Zebra-compatible USB label printer.

- Python 3.12+, asyncio, FastAPI, single process.
- TOML configuration and templates.
- Safe `${placeholder}` substitution inside ZPL field data.
- Linux USB printing via the kernel `usblp` driver (`/dev/usb/lp*`).
- Printer discovery by USB VID/PID/serial, not by unstable `lp0` numbering.
- Optional per-printer media profile (label size, resolution, gap/mark/
  continuous tracking, fine alignment offsets) with calibration and built-in
  test-print commands.
- Batch printing: print ordered labels as one non-interleaved job, with an
  opt-in single cut after the final label; single-label print jobs can also
  opt in to a cut on cutter-enabled printers.
- Template management API (admin scope) with atomic TOML persistence and
  optional label dimensions (`width_mm`, `height_mm`, `gap_mm`).
- In-memory FIFO queue per printer; jobs wait while the printer is off or
  unplugged and resume when it comes back.
- REST API, interactive Swagger docs, and `zplly doctor` diagnostics.
- Management UI foundation: same-origin React + strict TypeScript SPA served
  by the server, with browser API-key authentication, typed SDK generated from
  the OpenAPI schema, and `zplly openapi` schema export/check.
- Scoped API-key authentication, key management CLI, and an XDG-configured
  client; see [`PLAN.md`](https://github.com/very-concerned/zplly/blob/main/PLAN.md).

## Installation

The package is split into optional extras:

```bash
pip install 'zplly[server]'   # server + CLI (FastAPI, Pydantic, Uvicorn)
pip install 'zplly[client]'   # client-only CLI; currently stdlib-only
```

The base package contains the shared code and the stdlib HTTP client. The
`client` extra is currently empty, but exists so client-only installs are
explicit and can gain dependencies later. Server-only dependencies are not
installed for `zplly[client]`, so client commands such as `zplly print` work
with no third-party packages. `zplly serve` reports a clear error if the
`server` extra is missing.

## Releases and container image

Releases are built and published from GitHub Actions on `v*` tags: wheel/sdist
on GitHub Releases and PyPI, plus a multi-arch `linux/amd64`/`linux/arm64`
image at `ghcr.io/very-concerned/zplly` with SBOM and provenance. See
[`RELEASING.md`](https://github.com/very-concerned/zplly/blob/main/RELEASING.md) for the release process, verification
commands, repository ruleset/environment setup, and container usage.

The container runs `zplly serve` as an unprivileged user, with config mounted at
`/etc/zplly`. Set `[server] host = "0.0.0.0"` in the mounted config so it
listens inside the container, and publish the port only on host loopback unless
fronted by a reverse proxy. It needs host `usblp` and USB device passthrough
(for example `--device /dev/usb/lp0` plus the device's group ID); for the most
reliable USB hot-plug recovery, a host systemd install is still the recommended
setup.

## Development

The dev environment is managed with [mise](https://mise.jdx.dev/), [uv](https://docs.astral.sh/uv/), and Node 24 (for the frontend build):

```bash
mise install
mise run setup        # uv sync --extra server --extra client + npm ci --prefix web
mise run check        # Python checks + frontend checks/build
```

`mise run format`, `mise run lint`, `mise run typecheck`, and `mise run test`
run the Python steps; `mise run web-format`, `web-lint`, `web-typecheck`,
`web-test`, `web-build`, and `web-check` run the frontend steps. Frontend
sources live in `web/` and use strict TypeScript; `mise run web-dev` starts Vite
with an API proxy to Uvicorn on port 8000. `web/.npmrc` sets
`min-release-age=3` so npm refuses packages published in the last three days
(the lockfile also pins patched transitive dev dependencies). Node/npm are
build-time dependencies only—deployment does not need Node, and the API/CLI
work without building the frontend.

The frontend API client/SDK is generated from the FastAPI OpenAPI schema. The
canonical `web/openapi.json` is committed; `web/src/api/generated/` is ignored
and regenerated automatically before `dev`, `build`, `lint`, `typecheck`, and
`test` (or manually with `npm --prefix web run api:generate`). After changing
API routes or schemas, update the spec and client:

```bash
mise run api-generate   # writes web/openapi.json + web/src/api/generated/
```

`uv run zplly openapi --check web/openapi.json` verifies the committed spec
matches the backend schema; CI runs it alongside the frontend checks/build
(which regenerate the TypeScript client and fail if generation or compilation
fails).

Versions are updated across `pyproject.toml`, `uv.lock`, `web/package.json`,
`web/package-lock.json`, and `web/openapi.json` with:

```bash
uv run python scripts/bump_version.py patch   # or minor, major, or X.Y.Z
# or: mise run bump-version -- patch
```

Python reads its version from installed package metadata (`zplly.__version__`),
so no Python source version needs manual updating.

GitHub Actions (`.github/workflows/ci.yml`) runs format, lint, type checks, and
tests on Python 3.12 and 3.13 (x86_64), builds the wheel and sdist, verifies a
client-only wheel install with the expected extras metadata, and runs the test
suite on emulated Linux arm64 (via QEMU) to check arm64 dependency wheels and
packaging. The built distributions are uploaded as workflow artifacts. Actual
Raspberry Pi hardware validation is still a manual deployment step.

## Configuration

Copy or adapt [`zplly.toml`](https://github.com/very-concerned/zplly/blob/main/zplly.toml). Relative paths resolve relative to
the config file.

```toml
[server]
host = "127.0.0.1"
port = 8000

[templates]
directory = "templates"

[auth]
keys_file = "api_keys.toml"   # relative to this config file; stores hashed keys

[[printers]]
id = "shipping"
name = "Shipping label printer"
backend = "usb"
vendor_id = 0x0a5f
product_id = 0x0084
serial = "YOUR_PRINTER_SERIAL"       # strongly recommended
# usb_port = "3-4"            # optional disambiguator/fallback
poll_interval_seconds = 2.0
write_timeout_seconds = 30.0

[printers.media]
tracking = "gap"              # gap | mark | continuous
width_mm = 50.8               # 2 inch
height_mm = 25.4              # 1 inch
dpmm = 8                      # 203 dpi = 8 dots/mm
# gap_mm = 3.0                # optional descriptive metadata
label_top_dots = 0            # optional; ^LT range -120..120
left_shift_dots = 0           # optional; ^LS sign/range -9999..9999

[printers.cutter]
enabled = true                # optional; required for batches with cut = true
```

Queue limits and retention default to the values in `zplly.toml`; unknown keys
and invalid values fail startup. Printers and templates are file-managed and
read-only through the API for now.

All `/api/v1` endpoints require a bearer API key; `/healthz` is public. Create
the key file with `zplly apikey create` before starting the server; a missing
key file makes `zplly serve` exit with instructions. Keys are stored only as
SHA-256 hashes and the file is written with mode `0600`.

```bash
# In the same directory as zplly.toml; creates ./api_keys.toml.
uv run zplly apikey create --config zplly.toml --name dev --scope admin

uv run zplly apikey list --config zplly.toml
uv run zplly apikey revoke --config zplly.toml --name dev
```

The plaintext token is printed once by `apikey create`; save it then. Adding or
revoking keys requires a server restart because keys are loaded at startup.
`api_keys.toml` is listed in `.gitignore`; do not commit real key files.

### Media profile and alignment

`[printers.media]` is optional for ordinary printing, but `calibrate` and
`test-print` require it. It describes the stock currently loaded in that
printer; it does not rewrite template ZPL. Values:

- `tracking`: `gap` (web/gap sensor, `^MNY`), `mark` (`^MNM`), or `continuous`
  (`^MNN`).
- `width_mm` / `height_mm`: physical label size, not including the gap.
- `dpmm`: printhead resolution in dots per millimetre (203 dpi = 8, 300 dpi = 12).
- `label_top_dots` / `left_shift_dots`: optional fine alignment. These use the
  ZPL command signs: positive `label_top_dots` moves content down (`^LT`),
  positive `left_shift_dots` shifts content left (`^LS`). If omitted,
  calibration leaves the printer's existing values alone.
- `gap_mm`: optional descriptive metadata for the stock (not sent to the
  printer).

`zplly calibrate` applies the profile's print width, tracking, optional
alignment commands, and label length for continuous media; runs `~JC` media
calibration; and saves the settings with `^JUS`. Calibration feeds 1–4 blank
labels, so wait for it to finish before printing. `zplly test-print` renders a
built-in test label sized to the profile (including a `Chars: ^~_\` escaping
check) and waits for the resulting job to finish.

### Finding USB identity and permissions

With the printer connected and powered on:

```bash
lsusb
ls -l /dev/usb/lp* /sys/class/usbmisc/lp*

# Walk from an lp device up to its USB device and print matcher fields.
p=$(readlink -f /sys/class/usbmisc/lp0)
while [ ! -f "$p/idVendor" ]; do p=$(dirname "$p"); done
for f in idVendor idProduct serial manufacturer product; do
  printf '%s=%s\n' "$f" "$(cat "$p/$f" 2>/dev/null || echo '(not provided)')"
done
```

The device node is usually `root:lp` with mode `0660`. Add the service user to
the `lp` group (or install a udev rule), and make sure the printer is not held
by CUPS or another process. On Raspberry Pi OS/Debian, `usblp` provides
`/dev/usb/lp*`; Arch Linux uses the same interface.

## Templates

One TOML file per template in the templates directory; the filename stem is
the template ID (`templates/shipping.toml` → `shipping`).

```toml
name = "Shipping label"
description = "4 x 6 inch shipping label"
width_mm = 101.6
height_mm = 152.4
gap_mm = 3.0
zpl = '''
^XA
^CI28
^FO40,40^A0N,40,40^FDOrder: ${order_id}^FS
^FO40,100^A0N,40,40^FDName: ${customer_name}^FS
^XZ
'''
```

- `name` defaults to the template ID. `description`, `width_mm`, `height_mm`,
  and `gap_mm` are optional metadata; dimensions must be finite and greater
  than 0, and `gap_mm` must be finite and at least 0. Metadata is returned by
  the API for display and future preview support; it does not change printing.
- Placeholders use `${identifier}` and are allowed only inside `^FD`/`^FV`
  field data. A placeholder in a command parameter is rejected.
- Data values must be flat JSON scalars: string, integer, finite number, or
  boolean. `null`, arrays, and objects are rejected. Extra keys are ignored.
- Fields containing placeholders get a `^FH` hex-escape indicator injected by
  the renderer. Values cannot terminate a field or inject ZPL commands.
- Control characters in string values (newlines, tabs, etc.) are rejected in
  v1; use separate fields or literal template content for multiple lines.
- Non-ASCII output requires a suitable code page/font (for example `^CI28`).
- `$$` inside field data produces a literal `$`.

Templates are validated at startup; invalid templates fail fast. The admin
API can also create, replace, and delete templates; it validates before writing
and atomically persists `templates/<id>.toml`. Direct edits to template files
still require a server restart.

## Running

Create an API key before starting the server, and capture the one-time token:

```bash
uv run zplly apikey create --config zplly.toml --name dev --scope admin
export ZPLLY_API_KEY='zplly_...'   # token printed by the command above
```

Then validate, start, and operate the server:

```bash
uv run zplly validate-config --config zplly.toml
uv run zplly doctor --config zplly.toml
uv run zplly serve --config zplly.toml

# With the server running (in another terminal, with ZPLLY_API_KEY set):
uv run zplly calibrate --config zplly.toml --printer shipping
# Wait for calibration to finish feeding labels, then:
uv run zplly test-print --config zplly.toml --printer shipping
```

- `doctor` checks configuration/templates, lists visible `usblp` devices with
  the configured media profile, and probes each configured printer without
  printing. It exits non-zero if the config is invalid or any configured
  printer is not online.
- `serve` starts a single Uvicorn process. Do **not** run multiple workers or
  instances: the job queue is in memory and multiple processes would race for
  the same printer. It refuses to start if the API keys file is missing and
  prints the `apikey create` hint.
- `calibrate` and `test-print` are clients of the running server (using the
  host/port from the config); the server owns the printer so commands are
  serialized with print jobs. They need an `admin` key from `--api-key`,
  `ZPLLY_API_KEY`, or `[client] api_key` in the XDG client config (in that
  precedence order). `test-print` accepts `--timeout SECONDS` (default 30) for
  waiting on completion; an offline printer leaves the job queued, and the CLI
  reports the timeout.
- Interactive API docs: <http://127.0.0.1:8000/docs> (and
  `/openapi.json`). Swagger UI loads its own static assets from a CDN; that is
  the only external request, made by the browser. The service itself makes no
  outbound requests and has no preview/external-service integration.

## Printing from the CLI

`zplly print` submits a job to any reachable zplly server. It does not read the
server configuration file; connection defaults live in an optional XDG client
config:

```toml
# $XDG_CONFIG_HOME/zplly/config.toml
# (usually ~/.config/zplly/config.toml)
[client]
server = "http://zplly.local:8000"
printer = "shipping"
api_key = "zplly_..."
```

This file is read automatically if present. `XDG_CONFIG_HOME` is respected;
when it is unset or relative, `~/.config` is used. A missing default file is
fine, and the file may set only some of the fields. Use `--client-config PATH`
to point at a different file (which must exist). If the file contains
`api_key`, restrict permissions with `chmod 600`; the CLI prints a warning on
stderr when it finds a key in a group- or world-accessible file.

With defaults configured:

```bash
zplly print --template shipping \
  --data '{"order_id": "ORD-1234", "customer_name": "Ada Lovelace"}'

zplly print --template shipping --data-file order.json

zplly print --template asset -d asset_id=123 -d asset_location=wherever
zplly print --template shipping -d order_id=ORD-1234 -d customer_name=Ada
```

Flags:

- `--server URL` and `--printer ID` override the client config.
- `--api-key TOKEN` overrides the API key. Precedence is `--api-key`, then the
  `ZPLLY_API_KEY` environment variable, then `[client] api_key` in the client
  config. This precedence applies to `print`, `calibrate`, and `test-print`.
- `--data JSON`, `--data-file PATH` (`-` reads stdin), or repeated
  `-d KEY=VALUE` / `--data-item KEY=VALUE` (alias: `--set KEY=VALUE`) supply
  template data. `-d` values are always strings (so `asset_id=123` renders as
  `123`, preserving leading zeros); JSON preserves strings, integers, finite
  numbers, and booleans. Do not mix the three sources. With no data source,
  `{}` is sent.
- `--cut` cuts once after the label; requires a cutter-enabled printer and a
  single-label template. Without it the default is no cut.
- `--reference TEXT` sets the optional client reference.
- `--wait` polls until the job finishes and exits non-zero unless it reaches
  `completed`; `--timeout SECONDS` controls the wait (default 30). Without
  `--wait`, the command returns as soon as the server accepts the job and
  prints its ID and status (including a blocked reason if the printer is
  offline).
- `--client-config PATH` selects a specific client config file.

`calibrate` and `test-print` still use the local server config (`--config
zplly.toml`) for the server address and local media profile, but fall back to
`[client] api_key` in the XDG client config when no `--api-key` or
`ZPLLY_API_KEY` is supplied. They also accept `--client-config PATH`.

### Deploying as a systemd service

This example targets Debian/Raspberry Pi OS or Arch Linux with Python 3.12+,
using a dedicated `zplly` system user and a root-owned virtual environment
under `/opt/zplly`. Neither `uv` nor `mise` is required on the target.

Raspberry Pi OS Bookworm ships Python 3.11; install Python 3.12 (or newer)
first and adjust `python3.12` below if needed.

#### 1. Build and copy the wheel

On the development machine:

```bash
mise run web-build   # builds the UI into zplly/web_static/
uv build
# produces dist/zplly-<version>-py3-none-any.whl
scp dist/zplly-*.whl target:/tmp/
```

The wheel is pure Python; it contains no platform-specific code. The
`[server]` extra installs FastAPI, Pydantic, and Uvicorn. Building the frontend
first bundles the management UI assets; without `mise run web-build`, the wheel
still works as an API/CLI server and `/` shows a build hint. Release wheels and
container images include the built UI.

#### 2. Create the service user and virtual environment

On the target:

```bash
# Service account; no login shell. Add it to the "lp" group for /dev/usb/lp*.
sudo useradd --system --home-dir /opt/zplly --shell /usr/sbin/nologin --user-group zplly
sudo usermod -a -G lp zplly

sudo install -d -o root -g root -m 0755 /opt/zplly
sudo python3.12 -m venv /opt/zplly/.venv
sudo /opt/zplly/.venv/bin/pip install --upgrade pip
sudo /opt/zplly/.venv/bin/pip install '/tmp/zplly-<version>-py3-none-any.whl[server]'
```

Use the actual wheel version in place of `<version>`. The single quotes matter:
the `[server]` extra is part of the package specifier, not a shell glob. If the
package is published to an index, `pip install 'zplly[server]'` is equivalent.

To install from a source checkout instead of a wheel, copy the project
(including `pyproject.toml`) to `/opt/zplly/src` and run:

```bash
sudo /opt/zplly/.venv/bin/pip install '/opt/zplly/src[server]'
```

The wheel route is preferred on a Raspberry Pi because it avoids installing a
build backend on the target.

Verify the installation:

```bash
/opt/zplly/.venv/bin/zplly version
```

#### 3. Install config and templates

The example config resolves `templates.directory` relative to the config file,
so `/etc/zplly/templates` is the natural location:

```bash
sudo install -d -o root -g root -m 0755 /etc/zplly /etc/zplly/templates
sudo install -o root -g root -m 0644 zplly.toml /etc/zplly/zplly.toml
sudo install -o root -g root -m 0644 templates/*.toml /etc/zplly/templates/
```

Edit `/etc/zplly/zplly.toml` for the target printer (VID/PID/serial, media
profile, etc.), and point the API key file at a writable service state
directory:

```toml
[auth]
keys_file = "/var/lib/zplly/api_keys.toml"
```

The config and templates are root-owned and only read by the service. Create
the state directory owned by the service user, then generate the first key
(plaintext is printed once):

```bash
sudo install -d -o zplly -g zplly -m 0700 /var/lib/zplly
sudo -u zplly /opt/zplly/.venv/bin/zplly apikey create \
  --config /etc/zplly/zplly.toml --name admin --scope admin
```

Save the printed token; `apikey create` and `apikey revoke` write
`/var/lib/zplly/api_keys.toml` atomically with mode `0600`. Restart `zplly`
after changing keys or templates because both are loaded at startup.

Validate the configuration and hardware access as the service user before
starting the daemon:

```bash
sudo -u zplly /opt/zplly/.venv/bin/zplly validate-config --config /etc/zplly/zplly.toml
sudo -u zplly /opt/zplly/.venv/bin/zplly doctor --config /etc/zplly/zplly.toml
```

`doctor` exits non-zero if any configured printer is offline or not accessible.
If `/dev/usb/lp*` is not writable by the `lp` group on your system, add an
appropriate udev rule for the printer (see "Finding USB identity and
permissions" above).

#### 4. Install and start the systemd unit

Create `/etc/systemd/system/zplly.service`:

```ini
[Unit]
Description=zplly ZPL print server
After=local-fs.target

[Service]
Type=simple
User=zplly
Group=zplly
SupplementaryGroups=lp
WorkingDirectory=/opt/zplly
ExecStart=/opt/zplly/.venv/bin/zplly serve --config /etc/zplly/zplly.toml
Restart=on-failure
RestartSec=2
Environment=PYTHONUNBUFFERED=1
StandardOutput=journal
StandardError=journal
SyslogIdentifier=zplly

# Allow an in-flight USB write to finish during graceful shutdown. Keep this
# larger than write_timeout_seconds in the config (default 30).
TimeoutStopSec=45

# Baseline hardening. NoNewPrivileges/ProtectSystem/ProtectHome do not block
# access to /dev/usb/lp* device nodes.
NoNewPrivileges=true
ProtectSystem=strict
ProtectHome=true
PrivateTmp=true
ProtectKernelTunables=true
ProtectControlGroups=true
RestrictSUIDSGID=true

[Install]
WantedBy=multi-user.target
```

Do not enable `PrivateDevices=true`: it would hide the USB printer device nodes.
The server runs as one process; do not add multiple workers or start a second
instance against the same printer.

Enable and start it:

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now zplly
systemctl status zplly
journalctl -u zplly -f
```

Verify the API:

```bash
curl http://127.0.0.1:8000/healthz
export ZPLLY_API_KEY='zplly_...'   # admin token from apikey create
curl -H "Authorization: Bearer $ZPLLY_API_KEY" \
  http://127.0.0.1:8000/api/v1/printers
```

With the service running, calibrate and test-print through the CLI (the CLI
uses the host/port in the config to reach the local server and needs an
`admin` key via `ZPLLY_API_KEY` or `--api-key`):

```bash
sudo -u zplly env ZPLLY_API_KEY="$ZPLLY_API_KEY" \
  /opt/zplly/.venv/bin/zplly calibrate \
  --config /etc/zplly/zplly.toml --printer shipping
# Wait for calibration to finish feeding labels, then:
sudo -u zplly env ZPLLY_API_KEY="$ZPLLY_API_KEY" \
  /opt/zplly/.venv/bin/zplly test-print \
  --config /etc/zplly/zplly.toml --printer shipping
```

To expose the API to other machines, use a reverse proxy with TLS or a
firewall as appropriate; all `/api/v1` routes require API keys, while
`/healthz` is public. A remote client can use the CLI with the XDG client
config described in "Printing from the CLI" (including `api_key`, or with
`ZPLLY_API_KEY`/`--api-key`).

#### 5. Updating

Build and copy a new wheel, then install it into the existing venv and restart:

```bash
sudo /opt/zplly/.venv/bin/pip install --upgrade '/tmp/zplly-<new-version>-py3-none-any.whl[server]'
sudo systemctl restart zplly
```

A restart drops queued in-memory jobs. Check that the queue is empty (or accept
the loss) before restarting, update any changed templates in
`/etc/zplly/templates`, and apply any key changes in
`/var/lib/zplly/api_keys.toml` (the key file and state directory are not
touched by package upgrades).

## Management UI

The server serves the built React + strict TypeScript management UI
same-origin after the API routes (built assets live in `zplly/web_static/` and
ship in release wheels/container images). The UI currently provides browser
API-key authentication, the app shell/navigation, template management
(searchable list, metadata/placeholder/ZPL detail view, and admin create/edit/
delete with server validation and delete confirmation), a printer dashboard
(status, media profile, queue depth, errors, and admin calibrate/test-print
actions with confirmations), jobs management (filters, details, polling for
active jobs, and cancellation for `print`/`admin` keys), and print submission
(single and batch forms with dynamic placeholder fields, cutter-aware cut
options, orderable batch items, validation, and job tracking). Read-scoped keys
can browse templates, printers, and jobs; template mutations and printer
maintenance require `admin`, while `print`/`admin` keys can submit and cancel
print jobs.

- Open `/` in a browser (or use `mise run web-dev` and `http://localhost:5173`
  during development; Vite proxies `/api`, `/healthz`, and `/openapi.json` to
  Uvicorn so CORS is unnecessary).
- Enter an API key created with `zplly apikey create` (for example an `admin`
  key for template editing). The key is verified with `/api/v1/auth/me`.
- The key is kept in memory by default. "Remember key on this device" is
  opt-in and stores it in `localStorage`; "Forget key" clears it and the query
  cache. A rejected key (`401`) clears stored auth and returns to the key
  screen.
- The UI loads no CDN assets and is served with a self-only Content Security
  Policy. Swagger UI at `/docs` remains available and loads its own CDN assets.
- If the frontend has not been built in a source checkout, `/` returns a build
  hint pointing to `/docs` while the API/CLI continue to work normally.

## REST API

All application endpoints are under `/api/v1` and require
`Authorization: Bearer <api-key>`. `/healthz`, `/docs`, and `/openapi.json` are
public. Errors use `{"error": {"code": "...", "message": "..."}}`.

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/healthz` | Liveness (printer offline does not make the server unhealthy). |
| `GET` | `/api/v1/auth/me` | Authenticated key name and scopes (any valid key), used by the UI. |
| `POST` | `/api/v1/print` | Render a template and enqueue a print job; optional `cut` after the label (`202`). |
| `POST` | `/api/v1/print/batch` | Render ordered labels as one batch job; optionally cut after the last label (`202`). |
| `GET` | `/api/v1/jobs` | Recent jobs; filters `printer`, `status`; `limit` 1–500 (default 100). |
| `GET` | `/api/v1/jobs/{id}` | Job status and error details. |
| `DELETE` | `/api/v1/jobs/{id}` | Cancel a job while it is still `queued`. |
| `GET` | `/api/v1/printers` | Configured printers with online/offline/error state, queue depth, and media profile. |
| `GET` | `/api/v1/printers/{id}` | One printer. |
| `POST` | `/api/v1/printers/{id}/calibrate` | Apply the media profile and run media calibration (feeds labels). |
| `POST` | `/api/v1/printers/{id}/test-print` | Enqueue a built-in test label sized to the media profile (`202`). |
| `GET` | `/api/v1/templates` | Template summaries, metadata, and placeholder names. |
| `GET` | `/api/v1/templates/{id}` | Template details including source ZPL and metadata. |
| `POST` | `/api/v1/templates` | Create a template and persist its TOML file (`201`). |
| `PUT` | `/api/v1/templates/{id}` | Replace a template and rewrite its TOML file. |
| `DELETE` | `/api/v1/templates/{id}` | Delete a template and remove its TOML file (`204`). |

### Authentication and API keys

Keys are generated with `zplly apikey create` (see "Configuration") and stored
only as SHA-256 hashes in the TOML key file:

```toml
[[keys]]
name = "laptop"
hash = "sha256$..."                 # 64 lowercase hex characters
scopes = ["print", "read"]
```

Scopes:

| Scope | Grants |
| --- | --- |
| `print` | `POST /api/v1/print`, `DELETE /api/v1/jobs/{id}` (cancel queued jobs) |
| `read` | `GET` jobs, printers, and templates |
| `admin` | Superset of `print` and `read`, plus `calibrate`, `test-print`, and template create/update/delete |

- Send keys as `Authorization: Bearer zplly_...`.
- The management UI accepts a key in the browser (verified via
  `/api/v1/auth/me`), keeps it in memory unless "Remember key on this device"
  is enabled, and sends it only in the same-origin `Authorization` header.
- In Swagger UI (`/docs`), click **Authorize** (top right), paste the raw key
  (without the `Bearer ` prefix), and confirm. The lock icons apply it to
  **Try it out** requests; `persistAuthorization` keeps it across reloads in
  that browser.
- Missing/invalid keys return `401 unauthorized` with `WWW-Authenticate: Bearer`;
  a valid key without the needed scope returns `403 insufficient_scope`.
- The plaintext token is shown only by `apikey create`; it is never stored or
  returned by the API. Use `apikey list` to see names/scopes and
  `apikey revoke` to remove one. Restart the server after key changes.
- Tokens are not logged; avoid putting them in URLs.

### Submit a print job

```bash
curl -X POST http://127.0.0.1:8000/api/v1/print \
  -H "Authorization: Bearer $ZPLLY_API_KEY" \
  -H 'Content-Type: application/json' \
  -d '{
        "printer": "shipping",
        "template": "shipping",
        "data": {"order_id": "ORD-1234", "customer_name": "Ada Lovelace"},
        "reference": "order-1234"
      }'
```

Response (`202 Accepted`):

```json
{
  "id": "…",
  "status": "queued",
  "printer": "shipping",
  "template": "shipping",
  "reference": "order-1234",
  "created_at": "…",
  "started_at": null,
  "finished_at": null,
  "bytes_total": 123,
  "bytes_written": null,
  "error": null,
  "blocked_reason": "printer_offline",
  "kind": "print",
  "item_count": 1
}
```

Poll `GET /api/v1/jobs/{id}` for progress. Rendered ZPL and request data are
not returned by the API and are dropped from memory when a job finishes.

Set `"cut": true` on the print request to cut once after the label. It requires
the printer to have `[printers.cutter] enabled = true`, a single-label template
(no managed `^MM`/`^XB`/`^PQ`/`^CN`/`~JK` commands), and otherwise returns
`409 cutter_not_enabled` or `422 invalid_cutter_template`. The default
`"cut": false` on cutter-enabled printers selects tear-off mode.

### Template management

`GET /api/v1/templates` and `GET /api/v1/templates/{id}` require the `read`
scope (or `admin`). Creating, replacing, and deleting templates requires
`admin`, validates the same fields and ZPL syntax as startup, and writes
`templates/<id>.toml` atomically before updating the in-memory template map.
Accepted jobs keep their already-rendered ZPL snapshot, so edits affect only
future submissions.

Create (`201 Created`, with a `Location` header):

```bash
curl -X POST http://127.0.0.1:8000/api/v1/templates \
  -H "Authorization: Bearer $ZPLLY_API_KEY" \
  -H 'Content-Type: application/json' \
  -d '{
        "id": "asset",
        "name": "Asset tag",
        "description": "Small asset label",
        "width_mm": 50.8,
        "height_mm": 25.4,
        "gap_mm": 3.0,
        "zpl": "^XA^FD${asset_id}^FS^XZ"
      }'
```

`PUT /api/v1/templates/{id}` is a full replacement: `zpl` is required,
`name` defaults to the template ID, and omitted optional metadata is cleared.
Return `200` with the updated template.

```bash
curl -X PUT http://127.0.0.1:8000/api/v1/templates/asset \
  -H "Authorization: Bearer $ZPLLY_API_KEY" \
  -H 'Content-Type: application/json' \
  -d '{
        "name": "Asset tag v2",
        "description": null,
        "width_mm": 50.8,
        "height_mm": 25.4,
        "zpl": "^XA^FD${asset_id}^FS^XZ"
      }'
```

`DELETE /api/v1/templates/{id}` returns `204 No Content`. Errors use
`409 template_exists`, `404 template_not_found`, `422 invalid_template` for
invalid template data/ZPL, and `500 template_storage_error` if the TOML file
cannot be written or removed. A missing templates directory is a storage
error; create it at startup/config time.

### Batch printing and cutting

A batch prints an ordered list of single-label items as one non-interleaved
job. Cutting is optional: `"cut": false` is the default and prints tear-off
labels without running the cutter; `"cut": true` additionally requires the
printer to have `[printers.cutter] enabled = true` and cuts once after the last
label.

```bash
curl -X POST http://127.0.0.1:8000/api/v1/print/batch \
  -H "Authorization: Bearer $ZPLLY_API_KEY" \
  -H 'Content-Type: application/json' \
  -d '{
        "printer": "shipping",
        "reference": "batch-1234",
        "cut": true,
        "items": [
          {"template": "asset", "data": {"asset_id": "123"}},
          {"template": "asset", "data": {"asset_id": "456"}}
        ]
      }'
```

The response is `202 Accepted` with the usual job fields plus
`"kind": "batch"`, `"template": "__batch__"`, and `"item_count"`. Poll the job
like any other; a batch occupies one queue slot and no other job can interleave
between its labels. Limits: 1–100 items per batch, `max_zpl_bytes` applies to
each item and to the combined batch stream, and each item must render exactly
one `^XA ... ^XZ` label.

How print mode and cutting are produced:

- In a batch, templates must not contain `^MM`, `^XB`, `^PQ`, `^CN`, or `~JK`;
  submission is rejected with `invalid_cutter_template` otherwise.
- On cutter-enabled printers, regular jobs (and test-print) explicitly select
  Tear-off (`^MMT,N`) inside their own label, so earlier batches cannot make a
  later single job auto-cut.
- A batch with `"cut": false` selects Tear-off (`^MMT,N`) on every label and
  never triggers a cut.
- A batch with `"cut": true` selects Cutter mode (`^MMC,N`) on its first label,
  carries `^XB` on every label except the last to suppress cutting/backfeed,
  and lets the last label trigger the single cut. A single print with
  `"cut": true` uses the same wrapper for its one label. Print mode is carried
  by the rendered labels themselves rather than a trailing restore format, so
  a partial or failed write cannot leave a cutter mode affecting the next
  regular job.

Cutting requires a printer with a cutter option and compatible firmware. The
batch write is one job: a zero-byte failure is retried, while a partial write
becomes `unknown` and is never retried or auto-cut again.

### Batch CLI

`zplly print-batch` submits the same request using the XDG client config,
`--server`/`--printer` overrides, and API-key precedence described under
"Printing from the CLI". The batch file is a JSON array of items:

```json
[
  {"template": "asset", "data": {"asset_id": "123"}},
  {"template": "asset", "data": {"asset_id": "456"}}
]
```

```bash
zplly print-batch --file batch.json                 # no cut (default)
zplly print-batch --file batch.json --cut           # cut once after last label
zplly print-batch --file - --cut --wait --timeout 60
```

`--file -` reads the JSON array from stdin. `--cut` requires the target
printer's config to have `[printers.cutter] enabled = true`; without it, the
server returns `409 cutter_not_enabled`. `--reference`, `--wait`, and
`--timeout` work the same as for `zplly print`.

### Job states

| Status | Meaning |
| --- | --- |
| `queued` | Waiting for earlier jobs and/or a usable printer. `blocked_reason` is `printer_offline`, `printer_error`, or `null`. |
| `sending` | A write is in progress. |
| `completed` | All bytes were accepted by the USB driver. This does not confirm that paper physically emerged. |
| `unknown` | The write failed after at least one byte was accepted. The job is not retried automatically; resubmit manually if needed. |
| `failed` | Terminal failure known to have sent no bytes. |
| `cancelled` | Cancelled while queued. |

Only one job is written at a time per printer. A job that fails before any byte
is accepted is retried at the head of the queue. If a write fails after some
bytes were accepted, the job becomes `unknown` to avoid duplicate labels.
Queued jobs are held indefinitely by default, bounded by queue limits. Jobs
and history are in memory and are lost on process restart; on graceful
shutdown the in-flight write is allowed to finish, while queued jobs are
dropped.

### Common errors

- `401`: `unauthorized` (missing or invalid API key)
- `403`: `insufficient_scope`
- `404`: `printer_not_found`, `template_not_found`, `job_not_found`
- `409`: `job_not_cancellable`, `media_profile_missing`, `cutter_not_enabled`
- `413`: `request_too_large` (HTTP body limit), `rendered_zpl_too_large`
- `422`: `validation_error`, `missing_value`, `invalid_value`, `invalid_cutter_template`
- `429`: `queue_full`
- `502`: `printer_command_failed`
- `503`: `printer_unavailable`

Test-print jobs use the reserved template name `__test_print__`. Calibration is
not a job: it runs only when the printer is online and does not feed into job
history.

## Security and current scope

- The server binds to `127.0.0.1` by default. All `/api/v1` endpoints require a
  scoped bearer API key; calibration and test-print require `admin`. `/healthz`
  and the API docs/schema are public. Use TLS (for example a reverse proxy)
  before exposing the API beyond a trusted network; bearer tokens are sent in
  plaintext over HTTP.
- API keys are hashed at rest in a mode `0600` key file; plaintext is shown
  only once at creation. Client configs containing `api_key` should be mode
  `0600`, and `ZPLLY_API_KEY`/`--api-key` can be used instead of storing the
  token. Keys are not written to logs.
- Request bodies, rendered ZPL, queue sizes, and retained job counts are
  bounded. Labels and job data are not written to logs.
- Template/printer CRUD, web UI, preview, and network printers are planned for
  later phases; see [`PLAN.md`](https://github.com/very-concerned/zplly/blob/main/PLAN.md).

## License

MIT — see [`LICENSE`](https://github.com/very-concerned/zplly/blob/main/LICENSE).
