# zplly — implementation plan

**Status:** implementation started; see [`README.md`](./README.md) for current
usage. Hardware-only checks (physical printing, power-cycle/unplug behaviour)
remain to be exercised on the target printer.

`zplly` is a small, self-hosted REST server that renders ZPL templates and
prints the result on a locally attached Zebra-compatible USB label printer. It
takes the useful ideas from `zpl-rest` (templates, data placeholders, a print
endpoint, job status) but is built around a local USB printer and an in-memory
queue instead of network printers and on-disk job history.

## 1. Goals and scope

### First usable release

- Python 3.12+, asyncio, FastAPI, single process.
- Configuration and templates in TOML files.
- Render `${placeholder}` values into ZPL with safe escaping.
- Print to a USB printer exposed by Linux `usblp` as `/dev/usb/lp*`.
- Discover the printer from USB identity (VID/PID/serial), not from `lp0`.
- Put printer discovery and writing behind a small backend interface. The USB
  backend is the only one in v1; a network backend (and later other OS USB
  backends) should fit behind the same interface without changing the queue,
  API, or jobs.
- Queue jobs in memory, FIFO per printer, one job at a time per device.
- Hold jobs while the printer is off or unplugged and resume when it returns.
- REST API for printing, printer status, job status, cancellation, template
  listing, and admin template CRUD with TOML persistence.
- Optional per-printer media profile (label size, resolution, tracking, fine
  alignment) with explicit calibration and built-in test-print commands.
  Calibration applies the profile, runs `~JC`, and saves settings; maintenance
  commands are serialized with print jobs by the server.
- Batches: an ordered list of labels is queued as one job and printed without
  interleaving. Cutting is opt-in via `cut = true` (requires a cutter-enabled
  printer): first label selects `^MMC,N`, non-final labels carry `^XB`, and the
  final label cuts once. Without `cut`, every label selects tear-off and no cut
  runs. Single-label print jobs also accept opt-in `cut = true` (same cutter
  wrapper; requires cutter-enabled printer and one label). Regular jobs without
  cut on cutter printers select tear-off inside their own label, so print mode
  is deterministic per job. The CLI exposes this as
  `zplly print --cut` and `zplly print-batch --file ... [--cut]`.
- CLI client (`zplly print`) for submitting jobs to a remote server, with
  optional XDG client defaults for the server URL, printer, and API key.
- Scoped bearer API keys stored only as hashes, with `zplly apikey`
  create/list/revoke management and client support for `api_key`,
  `ZPLLY_API_KEY`, and `--api-key`.
- Type-checked with `ty`, formatted/linted with `ruff`, developed with
  `mise`/`uv`.
- A pure-Python project wheel with no native code of our own. Dependencies are
  split into `zplly[server]` (FastAPI, Pydantic, Uvicorn) and `zplly[client]`
  (currently stdlib-only).

### Explicit non-goals for the first release

- Web UI, CORS, and multi-user management. API-key authentication and scopes
  are implemented for `/api/v1`; management endpoints and UI scoping remain
  future work.
- Persistent job queue/history. Queue and completed-job records disappear on
  restart, by design.
- Label preview rendering (Labelary or otherwise). The service makes no
  external service requests and no label data leaves the host in v1; any
  preview added later must be explicitly opt-in.
- Mustache or a general-purpose template language.
- Printer CRUD through the API. Printers remain config-file-managed because
  they contain hardware identity and startup behavior; template CRUD is
  available to admins.
- Network printers (TCP 9100), Windows/macOS USB printing, multi-instance
  deployment, or guaranteed physical print confirmation. Network printing is
  the most likely next backend; the backend boundary is designed for it.
- Full ZPL validation or ZPL generation helpers.

### Platform position

The first release targets Linux on x86_64 and aarch64. Development happens on
Arch Linux and deployment is expected on Raspberry Pi OS/Debian-like systems;
both use the same `usblp`/sysfs interface. Non-Linux USB support is deferred to
a separate backend, and a network backend is expected to arrive before it.

### Dependency and portability position

The policy is **stdlib-first, not stdlib-only**: add a dependency when it
removes meaningful complexity or risk, and keep the runtime set small.

- The base package has no mandatory third-party dependencies. The `server`
  extra contains `fastapi`, `uvicorn`, and `pydantic` (declared explicitly
  because the API layer imports it; FastAPI requires it too). Starlette is a
  FastAPI dependency. The `client` extra is currently empty because the CLI
  client uses only the standard library; it exists so client-only installs are
  explicit and can gain dependencies later.
- FastAPI and Pydantic come with a compiled `pydantic-core` dependency.
  Prebuilt wheels exist for Linux x86_64 and aarch64; that is the one
  unavoidable binary dependency when the server extra is installed. A
  `zplly[client]` install currently has no third-party or binary dependencies.
- Use plain `uvicorn`, not `uvicorn[standard]`, to avoid optional native
  acceleration packages such as `uvloop` and `httptools`.
- `httpx2` (pure Python, dev-only) is used for FastAPI's `TestClient` so API
  tests do not need a hand-written ASGI helper. Current Starlette deprecates
  the older `httpx` package for `TestClient`; nothing else is currently needed;
  see section 9.
- USB access uses only stdlib `os`/`sysfs` calls into the kernel `usblp`
  driver. No `pyusb`/`libusb` and no helper binaries.
- `mise` and `uv` are development conveniences only. Deployment only needs
  Python 3.12+ and `pip`/a venv (or an equivalent installer). `uv.lock` is
  committed for reproducible development, not required at runtime.
- The server must run as exactly **one process**. Multiple Uvicorn workers
  would each own a separate in-memory queue and race to open the same device.

## 2. Architecture

```
HTTP client
    │  JSON request
    ▼
FastAPI routes (/api/v1)
    │  validate + render immediately (snapshot the ZPL bytes)
    ▼
JobStore (in memory, bounded)
    │  FIFO queue per printer
    ├── worker: shipping ──┐
    └── worker: warehouse ─┤
                           ▼
                    PrinterBackend (USB in v1)
                    ├─ discovery: sysfs, polling, VID/PID/serial
                    └─ write: os.open/write, non-blocking
                           │  matching device → /dev/usb/lpN
                           ▼
                        Zebra printer
```

Main components, all inside the `zplly` package:

| Component | Responsibility |
| --- | --- |
| `config` | Load TOML with `tomllib`, validate strictly, produce typed frozen dataclasses. |
| `templates` | Load one TOML file per template at startup; validate IDs, metadata, and ZPL; persist CRUD changes atomically. |
| `rendering` | Parse placeholders and emit ZPL-safe field data. Independent of FastAPI. |
| `jobs` | In-memory job records, per-printer FIFO queues, worker state machines. |
| `printers.base` | Backend protocol: discover available devices/availability and write a job, with typed outcomes and errors. |
| `printers.usb` | Linux `usblp` backend: enumerate sysfs devices, match printers, and write `/dev/usb/lp*` without blocking the event loop. |
| `api` | FastAPI app factory, Pydantic request/response models, HTTP error mapping. |
| `cli` | `zplly serve`, `zplly doctor`, `zplly version`, using `argparse`. |

Domain objects and core logic use stdlib dataclasses and protocols, not Pydantic
models. Pydantic stays at the HTTP boundary. Printer backends are interfaces so
queue behaviour can be tested without hardware and future network or other-OS
backends can be added without touching the queue or API.

### Request flow

1. `POST /api/v1/print` validates the request against the configured printer
   and template.
2. The template is rendered **at submission time**. Missing data, bad values,
   renderer errors, and size limits are reported to the caller immediately.
3. The job stores an immutable snapshot of the rendering, so a later template
   edit cannot change an already accepted job.
4. The job is appended to the printer's FIFO queue and the API returns `202`
   with a job ID. The worker sends it whenever the printer is available.
5. While waiting, the job remains `queued` with a reason such as
   `printer_offline`. Jobs for different printers proceed independently.

## 3. Templates and rendering

One template per TOML file in the templates directory, with the filename stem
as the template ID (for example `shipping.toml` → `shipping`). The initial
schema is small:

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

Rules:

- `name` defaults to the template ID. `description`, `width_mm`, `height_mm`,
  and `gap_mm` are optional metadata for display and future preview support.
  Width and height must be finite and greater than 0; gap must be finite and
  at least 0. Metadata does not affect printing.

- Placeholder syntax is `${identifier}`, with identifiers matching
  `[A-Za-z_][A-Za-z0-9_]*`. There are no filters, loops, or conditionals in
  the first version. `$$` can be defined as the escape for a literal `$`.
- Data values are flat JSON scalars: string, integer, finite number, or
  boolean. `null`, arrays, and objects are rejected. Conversion to text is
  deterministic and documented (for example JSON `true` → `true`).
- A missing placeholder value is a `422`. Extra data keys are ignored.
- In the first version placeholders are only allowed inside field-data
  payloads (`^FD...^FS` and `^FV...^FS`). A placeholder in a command parameter,
  such as `^PQ${copies}`, is rejected. If variable copies are needed later,
  add an explicit typed `copies` request field rather than allowing raw
  command substitution.
- Unknown keys in template files are rejected so typos do not go unnoticed.
  Every template is validated at startup; invalid configuration fails fast with
  the file and field name.
- Admin API CRUD validates before writing and atomically replaces the TOML
  file, then updates the in-memory template map. Already-queued jobs keep their
  rendered ZPL snapshot; edits apply to new submissions only. Manual file edits
  still require a restart.

### ZPL-safe substitution

Interpolating user data directly into ZPL is unsafe: a value containing `^` or
`~` can terminate a field or issue printer commands. Substitution must be
ZPL-aware.

- For every field containing a placeholder, the renderer injects the correct
  `^FH` field-hexadecimal indicator immediately before that field's `^FD`/`^FV`
  command. `^FH` applies to one field at a time.
- Characters that could terminate a field, start a control command, collide
  with the hex indicator, start a backslash line-break sequence, or act as
  control bytes are emitted as hex escapes (for example `^` → `_5E`). Encoding
  is applied to values, and to any static template characters that would
  otherwise collide with the selected indicator.
- Values can therefore never introduce ZPL commands, regardless of their
  content. Template authors are trusted; request data is not.
- UTF-8 input is preserved, but printing non-ASCII text still depends on the
  template selecting a suitable code page/font (for example `^CI28`). Control
  characters in values (including newlines and tabs) are rejected with an
  invalid-value error in v1; raw control characters are never passed through
  silently. Multi-line labels can use separate fields or literal template
  content.
- Rendered ZPL has a configurable byte limit. Templates must contain at least
  one `^XA`/`^XZ` pair and must not contain NUL bytes; this is a sanity check,
  not a full ZPL parser.

## 4. Printers, discovery, and USB backend

### Identity and matching

A printer is configured with its USB identity rather than a device node:

```toml
[[printers]]
id = "shipping"
name = "Shipping label printer"
backend = "usb"
vendor_id = 0x0a5f          # four-digit USB VID
product_id = 0x0084         # four-digit USB PID
serial = "YOUR_PRINTER_SERIAL"     # replace with your printer's USB serial
# usb_port = "3-4"          # optional tie-breaker/fallback
poll_interval_seconds = 2.0
write_timeout_seconds = 30.0
```

- Device numbering (`/dev/usb/lp0` vs `lp1`) is not stable and is never used
  as identity.
- Device enumeration walks `/sys/class/usbmisc/lp*`, gets the device node from
  its `uevent`, and walks up to the USB device for `idVendor`, `idProduct`,
  `serial`, product/manufacturer strings, and port path.
- If multiple configured printers could match the same device, or one printer
  matches multiple devices and cannot be disambiguated by serial/port, the
  printer enters an `error` state and no job is sent until the configuration
  is unambiguous. We never guess which identical printer to use.
- A device is claimed by at most one worker at a time.

### Checking a printer's identity on Linux

With the printer connected and powered on, `lsusb` lists the model and IDs, and
`/sys/class/usbmisc/lp*` shows whether the kernel `usblp` driver created a
device node. To get the USB serial and the exact identity our matcher will use:

```bash
lsusb
ls -l /dev/usb/lp* /sys/class/usbmisc/lp*

# Walk up from an lp device to its USB device and print the matcher fields.
p=$(readlink -f /sys/class/usbmisc/lp0)
while [ ! -f "$p/idVendor" ]; do p=$(dirname "$p"); done
for f in idVendor idProduct serial manufacturer product; do
  printf '%s=%s\n' "$f" "$(cat "$p/$f" 2>/dev/null || echo '(not provided)')"
done
```

On the current development machine (Arch Linux) this found:

- **Printer:** Zebra GX420d (`ZTC GX420d`)
- **USB identity:** `0a5f:0084`
- **Serial:** `YOUR_PRINTER_SERIAL` (present in sysfs as `serial` and as
  `ID_SERIAL_SHORT` from `udevadm info -q property -p "$p"`)
- **Device node:** `/dev/usb/lp0`, exposed through `usblp`
- **Permissions:** `crw-rw---- root lp`; the current user is a member of `lp`,
  so the node is writable without extra udev rules.

The printer node exists even when the printer is idle; turning the printer off
or unplugging it should remove the USB device and node, which is what discovery
watches for. Actual power-cycle and unplug behaviour still needs verification
on this hardware while implementing the USB backend.

### Discovery and hot-plug

A background scanner polls sysfs every `poll_interval_seconds` (no `udev`
library or daemon dependency) and publishes online/offline changes. Workers
wait on those changes when idle; they do not busy-loop. Opening a device is
done per job, so a node that disappeared and reappeared under a different
`lpN` number is still found.

Printer status is one of `online`, `offline`, or `error`, with a machine-readable
reason such as `device_not_found`, `permission_denied`, `device_busy`,
`ambiguous_match`, or `io_error`. Permission and busy errors are surfaced
clearly rather than being reported as "printer off".

### Write path and failure semantics

- Open the character device with `O_WRONLY | O_NONBLOCK | O_CLOEXEC`, write the
  complete byte buffer while integrating with the asyncio loop, and close it.
  Non-blocking writes plus explicit writability waits give us a timeout without
  leaving a blocked thread behind.
- Track exactly how many bytes were accepted. `usblp` reports when a write has
  completed; a successful full write means the kernel/USB driver accepted the
  job.
- Timeout and error handling distinguish three cases:
  - **No bytes accepted:** safe to retry. The job stays at the head of the
    queue and is retried when the device is available (with a small backoff).
  - **Some, but not all, bytes accepted:** ambiguous. The job becomes `unknown`
    and is **not** retried automatically, to avoid printing a partial label
    twice. The queue moves on, and the client can explicitly resubmit.
  - **All bytes accepted:** the job becomes `completed`.
- `completed` means "handed to the USB printer driver", not "a physical label
  was confirmed". ZPL without a bidirectional status exchange cannot prove the
  latter, and paper/ribbon errors may not be visible to us. This limitation is
  documented in the API.
- On Linux, the device must be bound to the `usblp` driver and accessible to
  the service user (typically the `lp` group, or a udev rule). The same device
  must not be held by CUPS or another process; `EBUSY` is reported as a bus
  error. Target hardware needs a real validation pass; `O_NONBLOCK` and
  hot-unplug behaviour are part of that pass.

`zplly doctor --config ...` will inspect config, sysfs enumeration, matching,
permissions, and the `usblp` binding without printing anything. Deployment docs
will include the udev rule, group setup, systemd unit, and troubleshooting
steps.

## 5. Jobs and queue semantics

### States

| State | Meaning |
| --- | --- |
| `queued` | Accepted, waiting for earlier jobs and/or a usable printer. `blocked_reason` explains an offline/error wait. |
| `sending` | A write is currently in progress. |
| `completed` | All bytes were accepted by the USB driver. No automatic retry. |
| `unknown` | A write failed after at least one byte was accepted. Manual resubmission only. |
| `failed` | Terminal, non-retryable failure known to have sent no bytes (for example, a device/configuration error detected before the first write). |
| `cancelled` | Cancelled while still queued. |

Transitions are made under the job store lock on the single event loop.
`completed`/`failed`/`unknown`/`cancelled` are terminal; a retry is always a
new job, never a mutation of history.

### Queue behaviour

- FIFO per configured printer; jobs for different printers are independent.
- One writer per physical device. A printer that is offline holds its pending
  jobs in order; new jobs append behind them.
- By default there is no age limit on queued jobs: "hold until the printer
  comes back" is the required behaviour. Memory is bounded by queue limits,
  not by time.
- When the queue is full (total or per-printer limit), submission returns
  `429` with a stable error code. A rendered ZPL job over the size limit is
  rejected before enqueueing.
- Completed/failed/unknown records are retained in memory for a bounded time
  and count (initial default: one hour / configurable maximum). Status lookups
  and queued-job cancellation are supported. Rendered ZPL and raw request data
  are dropped once a job reaches a terminal state and are never written to logs.
- On graceful shutdown, stop taking new work and let the job currently being
  written finish within its timeout; queued jobs are lost because they are not
  persisted. On restart, clients see an empty history. This is acceptable per
  the requirements and must be stated in the docs so operators do not queue
  work across a restart.

## 6. REST API (draft)

All application endpoints are under `/api/v1`. Errors use a consistent JSON
envelope with a stable machine-readable `code` in addition to the HTTP status.
FastAPI's interactive docs (`/docs`) and schema (`/openapi.json`) are enabled.
Swagger UI loads its static assets from a third-party CDN in the browser; that
is an accepted exception to the no-external-requests rule. The service itself
makes no outbound requests.

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/healthz` | Liveness only. A missing printer does **not** make the server unhealthy. |
| `POST` | `/api/v1/print` | Render a template and enqueue a print job. |
| `POST` | `/api/v1/print/batch` | Render ordered single-label items as one batch job; optional `cut` after the final label (`kind: batch`). |
| `GET` | `/api/v1/jobs` | List recent jobs, optionally filtered by printer/status, bounded by `limit`. |
| `GET` | `/api/v1/jobs/{id}` | Job status and error details. |
| `DELETE` | `/api/v1/jobs/{id}` | Cancel a job if it is still `queued`. |
| `GET` | `/api/v1/printers` | Configured printers with online/error state, queue depth, last seen, media profile. |
| `GET` | `/api/v1/printers/{id}` | Details for one printer. |
| `POST` | `/api/v1/printers/{id}/calibrate` | Apply media profile and run media calibration (feeds labels; exclusive with print jobs). |
| `POST` | `/api/v1/printers/{id}/test-print` | Enqueue a generated test label sized to the media profile (`template` is `__test_print__`). |
| `GET` | `/api/v1/templates` | List available templates with metadata and placeholders (no source ZPL). |
| `GET` | `/api/v1/templates/{id}` | One template's metadata and source, for inspection. |
| `POST` | `/api/v1/templates` | Create a template and atomically write its TOML file (`201`). |
| `PUT` | `/api/v1/templates/{id}` | Replace a template and rewrite its TOML file. |
| `DELETE` | `/api/v1/templates/{id}` | Delete a template and remove its TOML file (`204`). |

Example submission:

```json
POST /api/v1/print
{
  "printer": "shipping",
  "template": "shipping",
  "data": {
    "order_id": "ORD-1234",
    "customer_name": "Ada Lovelace"
  },
  "reference": "order-1234"
}
```

`reference` is optional client-supplied correlation data, not a uniqueness
constraint. The response is `202 Accepted` with the job ID and initial status.
Job responses expose metadata and progress (`bytes_total`, `bytes_written`)
but not the rendered ZPL.

Status codes: `401` missing/invalid API key, `403` insufficient scope, `404`
unknown printer/template/job, `409` cancellation of a job that is already in
progress/terminal, a missing media profile, or a duplicate template ID, `413`
oversized request/rendering, `422` invalid input/template or missing
placeholder values, `429` queue full, `500` template storage write/delete
failure, `502` printer command failure, `503` printer unavailable for
calibration.

### Authentication and scopes

- All `/api/v1` routes require `Authorization: Bearer <key>`; `/healthz`,
  `/docs`, and `/openapi.json` stay public.
- Scopes: `print` (submit print jobs and cancel queued jobs), `read` (jobs,
  printers, templates), and `admin` (superset of print/read plus calibration,
  test-print, and template create/update/delete). Missing/invalid keys return `401
  unauthorized` with `WWW-Authenticate: Bearer`; missing scope returns `403
  insufficient_scope`.
- Keys are stored only as `sha256$<hex>` hashes in the key file configured by
  `[auth] keys_file` (default `api_keys.toml` relative to the server config).
  `zplly apikey create` generates a high-entropy `zplly_...` token, writes the
  hash atomically with mode `0600`, and prints the token once; `list` and
  `revoke` manage existing keys. The server loads keys at startup and refuses
  to start if the key file is missing, so changes require a restart.
- Client authentication precedence is `--api-key`, then `ZPLLY_API_KEY`, then
  `[client] api_key` in the XDG client config. All client commands (`print`,
  `calibrate`, `test-print`) use this fallback and accept `--client-config`;
  `calibrate`/`test-print` still take the server address and local media
  profile from the local server config. Clients warn on stderr if a client
  config containing `api_key` is group/world-accessible.
- Tokens are never logged or returned by the API. The server still binds to
  `127.0.0.1` by default; TLS belongs at a reverse proxy for remote exposure.
  The future React UI will be served same-origin, so CORS is not enabled by
  default.

## 7. Configuration and CLI (draft)

Configuration is read once at startup from a TOML file passed with
`zplly serve --config PATH` (default: `zplly.toml` in the working directory).
Relative paths in the file resolve relative to the config file, not the
process working directory. Unknown keys and invalid values fail startup with a
clear message.

```toml
[server]
host = "127.0.0.1"
port = 8000

[templates]
directory = "templates"       # relative to this file

[auth]
keys_file = "api_keys.toml"   # hashed API keys; relative to this file

[queue]
max_pending_total = 1000
max_pending_per_printer = 100
max_zpl_bytes = 131072
max_request_bytes = 1048576
retained_jobs = 10000
retention_seconds = 3600

[[printers]]
id = "shipping"
name = "Shipping label printer"
backend = "usb"
vendor_id = 0x0a5f
product_id = 0x0084
serial = "YOUR_PRINTER_SERIAL"
poll_interval_seconds = 2.0
write_timeout_seconds = 30.0

[printers.media]
tracking = "gap"              # gap | mark | continuous
width_mm = 50.8
height_mm = 25.4
dpmm = 8                      # 203 dpi
# gap_mm = 3.0                # optional descriptive metadata
label_top_dots = 0            # optional; applied only when set
left_shift_dots = 0           # optional; ZPL ^LS sign (positive shifts left)
```

The media profile is optional for ordinary template printing (templates remain
the layout source of truth) but is required by calibration and test-print. The
CLI uses `argparse`; no extra CLI framework is added for it. Subcommands:
`serve` (starts Uvicorn programmatically, single worker), `doctor`, `calibrate`
and `test-print` (clients of the running server, using the local config's
host/port so the server can serialize them with print jobs), `print`,
`validate-config`, and `version`.

`zplly print` talks to any reachable server and reads optional defaults from
`$XDG_CONFIG_HOME/zplly/config.toml` (falling back to
`~/.config/zplly/config.toml`) when present:

```toml
[client]
server = "http://zplly.local:8000"
printer = "shipping"
```

`--server`/`--printer` override the file, `--client-config PATH` selects
another file, and template data comes from exactly one of `--data JSON`,
`--data-file PATH` (or stdin with `-`), or repeated `-d KEY=VALUE` /
`--data-item KEY=VALUE` (alias `--set`) strings. The optional `api_key` field
(config mode `0600` recommended) is overridden by `ZPLLY_API_KEY` and
`--api-key`. `zplly apikey create/list/revoke --config <server-config>`
manages the server key file and needs no running server.
The command returns after the server accepts the job unless `--wait` is given;
`--wait` exits non-zero unless the job reaches `completed`.

## 8. Security and privacy

- Default bind address is loopback; no unauthenticated public deployment.
- Request data is untrusted text: ZPL-safe escaping and field-only placeholder
  positions prevent ZPL command injection.
- Request bodies, rendered ZPL, queue sizes, and retained job counts are
  bounded. Template IDs map to loaded templates; clients never supply file
  paths.
- Job logs contain IDs, states, byte counts, and error codes — not ZPL, label
  data, or secrets. Rendered content is kept only while a job is pending.
- The service makes no outbound network requests in v1. The interactive
  Swagger docs are enabled; their browser-side CDN assets are the one accepted
  external request and carry no label data. No preview service is called, so
  label data cannot leave the host; any future preview integration must be
  explicitly opt-in.
- API keys are enforced on all `/api/v1` routes, stored only as hashes, and
  scoped; calibration/test-print require `admin`. Key files and client configs
  holding `api_key` should be mode `0600`; tokens are never logged. TLS
  termination is still expected at a reverse proxy for remote exposure.

## 9. Tooling, typing, and tests

- **Python:** 3.12+; use modern typing syntax and `StrEnum`/dataclasses where
  they fit.
- **Typing:** no `Any` and no untyped functions in our code. Pydantic models
  live only at the API boundary; core logic is plain typed Python. `ty check`
  is part of the required check command.
- **Lint/format:** `ruff format` and `ruff check` (including import sorting and
  pyupgrade rules). `mise run check` runs format check, lint, type check, and
  tests.
- **Environment:** `.mise.toml` pins Python 3.12 and `uv` and defines the
  tasks; setup runs `uv sync --extra server --extra client`. `ruff`, `ty`, and
  `httpx2` are pinned dev dependencies in `uv.lock`; `pyproject.toml` is the
  source of package metadata and tool configuration. The Python package lives
  in the top-level `zplly/` directory (no `src/` layout).
- **Tests:** stdlib `unittest` (including `IsolatedAsyncioTestCase`) with
  `httpx2` as a dev-only dependency for FastAPI's `TestClient`.
- **Fake hardware:** discovery is tested against temporary sysfs-shaped
  directory trees; the backend is tested through a scripted fake that can
  simulate offline devices, successful writes, zero-byte failures, partial
  writes, timeouts, and hot-plug. A real file in a temp directory can back an
  integration test of the open/write path.
- **CI and releases:** GitHub Actions runs the required checks on Python 3.12
  and 3.13, builds and uploads distributions, verifies client-only
  installation, and runs the test suite under emulated Linux arm64 (QEMU) as
  an architecture check. No hosted arm64 runner or repository-plan assumption
  is required. A tag-triggered release workflow verifies the tag/version and
  main ancestry, attests the build, publishes to PyPI via Trusted Publishing,
  creates a GitHub Release, and pushes a multi-arch GHCR image with
  SBOM/provenance. Branch/tag rulesets and protected environments are
  documented in `RELEASING.md`.
- **Coverage focus:** renderer escaping (caret, tilde, underscore, backslash,
  UTF-8, control/newline rejection, missing values, invalid types, placeholders
  outside fields),
  queue state transitions and ordering, offline→online recovery, partial-write
  no-retry rule, cancellation, limits, and error mapping.
- **Hardware acceptance checklist:** submit jobs while the printer is off,
  power it on and confirm FIFO printing; print values containing `^`, `~`, `_`,
  and non-ASCII text; unplug during a job and verify `unknown` rather than
  duplicate printing; replug and verify later jobs resume; verify permissions,
  `usblp` binding, and behavior when CUPS holds the device. CI runs lint,
  type checks, and tests on Linux; arm64 verification is the same pure-Python
  test suite plus the target-hardware smoke test.

## 10. Suggested implementation order

1. **Scaffold and contracts** — package layout, `pyproject.toml`, `.mise.toml`,
   `uv.lock`, config loader, template loader, typed domain models, renderer
   with its test suite, and `zplly version`/skeleton CLI.
2. **Queue and HTTP API** — job store, per-printer worker, fake backend,
   `/healthz`, `/api/v1/print`, job/printer/template endpoints, limits,
   cancellation, retention, graceful shutdown, and ASGI/queue tests.
3. **Real USB backend** — sysfs discovery, matching/ambiguity handling,
   non-blocking `/dev/usb/lp*` writer with timeouts and partial-write handling,
   `zplly doctor`, Arch/Debian/Raspberry Pi docs, and real-printer validation.
4. **API keys, CI, and releases** — bearer API keys with hashed storage,
   scopes, and `zplly apikey` management; deployment documentation; CI
   (x86_64 checks on Python 3.12/3.13, wheel/sdist build with client-only
   install verification, emulated arm64 tests, artifact upload); and
   tag-driven releases (GitHub Release with checksums/attestations, PyPI
   trusted publishing, multi-arch GHCR image with SBOM/provenance, Dockerfile,
   and `RELEASING.md`). Smoke testing on actual Raspberry Pi hardware remains
   future work. Native `.deb`/`.rpm` packages are intentionally deferred.
5. **Template metadata and CRUD** — optional dimensions metadata and admin
   create/replace/delete endpoints with atomic TOML persistence, as groundwork
   for the management UI. Printer management stays config-file based.
6. **Later** — printer CRUD, management UI, an explicitly opt-in preview
   integration, network (TCP 9100) backend, reprint/history features if they
   are still wanted.

## 11. Review decisions

1. **Platforms and backend boundary:** Linux x86_64/aarch64 is the only target
   for v1, with Arch Linux for development and Raspberry Pi OS/Debian-like
   systems for deployment. Printer backends sit behind an interface so a
   network backend can be added later (most likely first), and non-Linux USB
   backends after that. No queue/API redesign should be required.
2. **Template/printer management:** templates support admin CRUD through the
   API with atomic TOML persistence and optional metadata for the management UI.
   Printers remain config-file-managed until safe reload/save semantics are
   designed.
3. **Printer identity:** checked on the current development machine: Zebra
   GX420d, USB `0a5f:0084`, serial `YOUR_PRINTER_SERIAL`, exposed as `/dev/usb/lp0`
   via `usblp`; see section 4 for the check procedure and details. Serial-based
   matching is the default; port matching remains a fallback for printers that
   do not report a serial.
4. **Print confirmation:** `completed` means all bytes were accepted by the USB
   driver. Physical confirmation and status queries are out of scope for v1.
5. **Preview and external requests:** the service makes no external service
   requests and v1 includes no preview. Swagger docs are enabled; their
   browser-loaded CDN assets are the accepted exception. Any later preview
   integration must be explicitly opt-in.

There are no open design questions blocking implementation. Remaining
unknowns are hardware/runtime behaviours (power cycling, unplugging mid-job,
`O_NONBLOCK` writes, and actual print output), which are part of milestone 3.

## 12. Notes on the reference project

`zpl-rest` is useful for its interaction model: printers and labels are
resources, a print request names a template plus data, and job status is
observable. We keep those ideas and the optional client job reference.

We deliberately diverge on the implementation: no Node/Express, no JSON-file
database, no UI/WebSocket server, no network-only printer transport, no
implicit Labelary calls, no Mustache engine, and no raw text substitution.
`zplly` is a smaller, typed, single-purpose Python service whose reliability
work goes into the local queue and USB backend instead.
