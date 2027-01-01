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
- Management UI (post-0.2): a React + strict TypeScript single-page app served
  same-origin by the server, built around the OpenAPI schema, with template CRUD
  and printer/job visibility. See section 7.

### Explicit non-goals for the first release

- CORS, public multi-user login, server-side browser sessions, and API-key
  management through the UI. The management UI uses browser-supplied bearer
  keys and same-origin requests; keys are still created/revoked with the CLI.
  Printer editing remains config-file-managed.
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
  see section 10.
- USB access uses only stdlib `os`/`sysfs` calls into the kernel `usblp`
  driver. No `pyusb`/`libusb` and no helper binaries.
- `mise` and `uv` are development conveniences only. Deployment only needs
  Python 3.12+ and `pip`/a venv (or an equivalent installer). `uv.lock` is
  committed for reproducible development, not required at runtime.
- The management UI adds Node/npm tooling as a **development and release-build**
  dependency only. Built static assets ship in the wheel/container; there is no
  Node runtime in production, no CDN dependency for the UI, and no extra Python
  runtime dependency.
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
| `api` | FastAPI app factory, Pydantic request/response models, HTTP error mapping, and same-origin static serving of the built UI. |
| `cli` | `zplly serve`, `zplly doctor`, `zplly version`, `zplly openapi`, using `argparse`. |
| `web` (source only) | React + strict TypeScript SPA source, built with Vite; generated API types come from the server's OpenAPI schema. Not imported by Python at runtime. |

Domain objects and core logic use stdlib dataclasses and protocols, not Pydantic
models. Pydantic stays at the HTTP boundary. Printer backends are interfaces so
queue behaviour can be tested without hardware and future network or other-OS
backends can be added without touching the queue or API. The React UI is a
separate build-time artifact; the Python server serves its static output from
the same origin, so browser requests see one origin and CORS stays disabled.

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
| `GET` | `/api/v1/auth/me` | Authenticated key name and effective scopes (any valid key). Used by the UI to verify a key and gate actions. |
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
  The React UI is served same-origin, so CORS is not enabled by default; CORS
  remains an explicit non-goal for browser key authentication. See section 7.5
  for how the UI handles keys.

## 7. Web management UI

The management UI is a React + TypeScript single-page application (SPA) served
same-origin by the existing FastAPI process. The REST API and CLI remain fully
usable without it. The UI is built at development/release time with Vite and
ships as static assets in the wheel and container image; production runs no
Node process, makes no outbound requests, and loads no CDN assets.

### 7.1 Scope and non-goals

The initial UI is the management surface for the existing API, with template
CRUD as the first complete workflow:

| Route | Scope | Purpose |
| --- | --- | --- |
| `/auth` | none (local screen) | Enter/verify an API key, choose whether to remember it, sign out. |
| `/templates` | `read` | Template list with ID, name, dimensions metadata, description, placeholders. |
| `/templates/new` | `admin` | Create a template (ID, metadata, ZPL). |
| `/templates/:id` | `read` | Template detail/source ZPL; edit/delete actions require `admin`. |
| `/printers` | `read` (actions `admin`) | Printer status/cards, queue depth, media profile, cutter flag, error; calibrate and test-print actions. |
| `/jobs` and `/jobs/:id` | `read` (cancel `print`) | Recent jobs with filtering, state/error details, polling, cancel queued jobs. |
| `/print` | `print` | Single-label and batch print forms driven by template placeholders and printer cutter capability. |

Out of scope for the initial UI:

- Printer editing (still TOML/config-file managed) and API-key
  creation/revocation (still `zplly apikey` CLI managed; server key reload still
  requires restart).
- Label preview rendering or any external preview service.
- Server-side sessions, cookies, login users, and CORS.
- Persisting job history or reprinting old jobs (the server intentionally does
  not retain submitted data or rendered ZPL).

### 7.2 Repository, build, and serving

- Add a top-level `web/` directory (sibling to `zplly/`) containing the SPA
  source, `package.json`, committed `package-lock.json` (with `min-release-age=3`
  in `web/.npmrc` plus patched transitive dev-dependency overrides), Vite/
  TypeScript/ESLint configuration, and tests. `node_modules/`, any legacy
  `web/dist/`, and the generated `zplly/web_static/` output are ignored by git.
- Pin Node LTS and npm in `.mise.toml`; add tasks for web setup (`npm ci`),
  dev server, build, format/lint/typecheck, tests, and API generation. Node is a
  development/CI/release-build dependency only.
- Vite builds directly into `zplly/web_static/`, which Hatchling includes in
  the wheel package and (via build artifacts) in the sdist. CI and release
  builds run `npm ci && npm run build` before `uv build`; a source build without
  the frontend still succeeds as an API/CLI-only package (the server shows the
  build hint at `/`), and a build check verifies release wheel/sdist assets plus
  the client-only install still has no Python server dependencies.
- FastAPI serves the SPA same-origin after the API routes:
  - `GET /assets/*` serves hashed Vite assets with immutable caching;
    `index.html` is served with no-cache semantics.
  - Non-API `GET` routes such as `/templates/:id` fall back to `index.html` for
    client-side routing. Unknown `/api/v1/*` paths keep returning JSON errors.
  - `/healthz`, `/docs`, `/redoc`, and `/openapi.json` retain their existing
    behavior (Swagger UI's CDN assets remain a separate exception to the no-
    external-requests rule; the management UI itself never loads the CDN).
  - UI responses set a restrictive CSP (`default-src 'self'; script-src 'self';
    style-src 'self'; img-src 'self' data:; connect-src 'self'; object-src
    'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'`) plus
    `X-Content-Type-Options: nosniff` and `Referrer-Policy: no-referrer`.
  - If assets have not been built in a source checkout, the API still starts;
    `/` returns a clear build hint (or links to `/docs`) and the server logs a
    warning instead of failing startup.
- Local development uses the Vite dev server with a proxy for `/api`,
  `/healthz`, and `/openapi.json` to Uvicorn, so there is no CORS requirement in
  development either. Production uses the static files packaged in the wheel.

### 7.3 TypeScript, linting, and frontend tests

- Use React function components with StrictMode, Vite, React Router
  (`react-router` v8+), TanStack Query for server state, React Hook Form + Zod
  for typed forms, and CSS Modules
  with CSS custom properties for a small accessible design system. No
  component/font/icon CDN; icons are local inline SVG components.
- TypeScript is configured with the strictest practical set: `strict`,
  `noUncheckedIndexedAccess`, `exactOptionalPropertyTypes`,
  `noImplicitOverride`, `noImplicitReturns`, `noFallthroughCasesInSwitch`,
  `noPropertyAccessFromIndexSignature`, `noUnusedLocals`,
  `noUnusedParameters`, `useUnknownInCatchVariables`, `verbatimModuleSyntax`,
  `allowUnreachableCode: false`, `allowUnusedLabels: false`, and
  `skipLibCheck: true` because third-party packages (including the code
  generator's declarations) are not strict-clean. All source files are
  `.ts`/`.tsx`; no JavaScript source.
- ESLint uses the flat config with `typescript-eslint` type-aware
  `strictTypeChecked` and `stylisticTypeChecked` rule sets, React Hooks rules,
  and explicit bans on `any`, unsafe member access, floating promises, and
  non-null assertions in hand-written code. Prettier handles formatting.
  `tsc --noEmit`/project build type-checking is a required check.
- No hand-written `any`; unknowns are narrowed with type guards (for example
  parsing the API error envelope), discriminated unions are handled with
  exhaustive `switch`/`never` checks, and component props are explicitly typed.
  Generated OpenAPI client files are excluded from lint rules and carry a
  generated `// @ts-nocheck` header because `@hey-api/openapi-ts` output is not
  `exactOptionalPropertyTypes`-clean; hand-written code remains strict and
  consumes the generated types. Npm installs enforce a three-day minimum
  release age (`min-release-age=3` in `web/.npmrc` and user npm config).
- Tests use Vitest + React Testing Library + `user-event` + MSW. MSW handlers
  are typed against the generated OpenAPI paths/response types so test fixtures
  cannot drift from the contract. Component tests cover auth gating and storage,
  401/403 handling, template CRUD forms/server validation, polling behavior, and
  destructive confirmations. A Playwright smoke test for auth + template CRUD
  can be added with the template CRUD UI layer.

### 7.4 OpenAPI-driven API layer

All UI HTTP interactions are generated from the server's OpenAPI schema; there
are no hand-maintained DTOs or ad-hoc `fetch` calls.

- Add a backend `zplly openapi --output PATH` command and `--check PATH` mode.
  It builds the FastAPI OpenAPI schema deterministically (without starting
  workers or requiring real printers/keys) and writes pretty-printed JSON. A
  Python test verifies the schema includes the bearer security scheme, error
  envelope/status responses, and every `/api/v1` operation.
- Add `GET /api/v1/auth/me`, requiring any valid bearer key (no particular
  scope), returning the key `name` and effective `scopes`. This lets the UI
  verify a key and decide which admin/print controls to enable without needing
  the `read` scope just to test authentication.
- Check in the canonical `web/openapi.json` and generate the typed client, SDK,
  and model files under `web/src/api/generated/` with `@hey-api/openapi-ts`
  (pinned exact version) from that file. Generated files are ignored by git and
  regenerated automatically before frontend dev/build/lint/typecheck/test (and
  by `mise run setup`); no generated type is edited by hand and there is no
  committed generated-code copy to drift out of sync.
- Use the generated fetch client + SDK (built into the generated output) rather
  than hand-written fetch calls. A thin typed `apiClient` module configures its
  `auth`/interceptors from the auth store and wraps SDK calls to:
  - attach the current `Authorization: Bearer <key>` header from the auth store,
  - parse the typed `{error: {code, message}}` envelope with a type guard into a
    typed `ApiError` (status + code + message),
  - route 401 responses through the auth-actions callback (clear key/cache,
    return to `/auth`) and expose 403/409/422/5xx errors to screens.
- Scripts: `npm run api:generate` regenerates the ignored client from
  `web/openapi.json`; npm lifecycle hooks run it before dev/build/lint/
  typecheck/test, while `npm run check` regenerates once and then runs the
  checks sequentially. CI runs `zplly openapi --check web/openapi.json` and the
  frontend checks/build, so any backend API change and the checked-in
  `web/openapi.json` must land together.
- TanStack Query owns server state with query keys built from generated path
  parameters and query objects. Mutations invalidate specific template/job
  queries. Printers and active jobs poll with `refetchInterval` (and stop in
  background); terminal jobs stop polling. Auth state is not cached in query
  data; clearing auth also clears the QueryClient cache.

### 7.5 Authentication in the browser

A browser-configured bearer API key is a reasonable fit for this self-hosted,
same-origin, single-operator tool; it is not a server-side login system and does
not require cookies or CORS. It reuses the existing API-key model rather than
introducing a second authentication mechanism. The trade-off is that a token
accessible to JavaScript is exposed if the page has an XSS bug or the browser
profile is compromised; we mitigate that with CSP, React escaping, no untrusted
HTML, no external scripts, and an explicit opt-in for persistence.

Flow and storage rules:

- On first load (or after logout) `/auth` asks for an API key. The input is
  masked with a show/hide toggle, `autocomplete="off"`, and is never placed in a
  URL, query string, log, cache key, or error message.
- Submitting the key calls `GET /api/v1/auth/me` with
  `Authorization: Bearer <key>` to verify it and obtain the key name and
  scopes. Only after success does the app enter the shell.
- By default the key lives only in memory (React auth context); reloading
  requires re-entering it. A checkbox "Remember key on this device" (off by
  default) persists it in `localStorage` under a versioned key (for example
  `zplly.ui.apiKey.v1`). The screen warns that anyone with access to the
  browser profile can read a remembered key and recommends HTTPS whenever the
  server is reachable remotely. "Forget key" clears memory, `localStorage`, and
  the QueryClient cache, then navigates to `/auth`.
- If a remembered key exists on startup, it is verified with `/auth/me`; an
  invalid/revoked key is cleared from memory and storage and the user is sent
  to `/auth`. Any authenticated request returning `401 unauthorized` triggers
  the same clear-and-reauth flow (guarding against loops). `403
  insufficient_scope` keeps the key and shows an inline permission message;
  admin/print controls are hidden or disabled based on `/auth/me` scopes.
- No key is sent anywhere except the same-origin `/api/v1` Authorization header.
  No cookies, CSRF tokens, or server-side sessions are introduced. If the
  project later adds multi-user accounts or stronger session protection, an
  HttpOnly cookie session can replace the browser-held key without changing the
  REST API's bearer-key model for CLI/API clients. For remote deployments, TLS
  at a reverse proxy remains required so the key is not sent in cleartext.
- Key creation/revocation remains in `zplly apikey`; the UI explains this and
  does not attempt to manage the key file.

### 7.6 Screens and behaviour

- **Auth gate:** centered key form with verification loading/error states,
  remember checkbox, and a short explanation of where the key is stored.
- **App shell:** top navigation (Printers, Templates, Jobs, Print), current key
  name/scopes and Forget key action, responsive layout, accessible focus and
  keyboard navigation, and a light/dark color scheme via CSS variables.
- **Printers:** cards/table with status badge, device path, pending jobs, last
  seen, error code/message, media profile, and cutter capability. Admin-only
  Calibrate and Test print actions show explicit confirmations (calibration
  feeds labels) and surface job completion/errors. No printer editing.
- **Templates (primary CRUD workflow):** list/search with metadata and
  placeholders; detail with source ZPL in escaped `<pre>`; create/edit form for
  ID (create only), name, description, width/height/gap metadata, and ZPL;
  delete confirmation. Show API `invalid_template`/`validation_error` messages
  near the form, preserve input on failure, and invalidate list/detail caches
  after mutations. Placeholders are shown from the server response; no local
  ZPL preview is attempted.
- **Jobs:** table with job ID/reference/template/kind/item count/printer/status/
  timestamps/error and printer/status filters; detail view; cancel queued jobs
  when permitted; polling only while jobs are queued/sending and page is
  visible.
- **Print:** template selection drives placeholder inputs; printer selection
  exposes cut only when the printer reports `cutter_enabled`; optional
  reference; submit then link to/track the resulting job. Batch mode adds an
  ordered item list (1–100) with the same data-entry component and a single cut
  option. Server validation remains authoritative; client checks mirror basic
  required/type constraints for usability.
- **Common states:** loading skeletons/spinners, empty states, inline error
  banners, toast/status messages, and typed confirmation dialogs for delete,
  cancel, calibrate, and test print. No optimistic updates for destructive
  template operations.

### 7.7 Development, CI, and release integration

- `.mise.toml` gains Node LTS, `setup` runs `npm ci` after Python sync,
  `web-dev`, `web-build`, `web-check` (format/lint/typecheck/tests/API drift/
  type build), and `api-generate` tasks. `mise run check` runs Python checks
  plus web checks; Python-only workflows continue to work without Node.
- CI adds a `web` job (Node + Python/uv for schema export) that runs the
  OpenAPI drift check, `npm ci`, format/lint/typecheck/tests, and `npm run
  build`. The distribution build job builds the web assets first, runs `uv
  build`, verifies wheel/sdist contents include the UI assets, and re-runs the
  client-only install check (still no FastAPI/Pydantic imported). The emulated
  arm64 job remains focused on the Python suite/wheel install.
- Release workflow builds the UI before `uv build`, preserving checksums,
  attestations, PyPI trusted publishing, and the multi-arch GHCR image; the
  container automatically includes the built assets through the wheel.
- README/RELEASING docs gain UI build/development instructions and note that
  the API/CLI work without building the frontend.

### 7.8 Planned PR stack layers

The current stack is `main <- feature/template-metadata-crud <-
feature/web-ui-foundation`. Build upward in reviewable layers, rebasing each
new layer onto the previous one:

1. `feature/template-metadata-crud` — template metadata + admin CRUD API
   (complete, bottom layer).
2. `feature/web-ui-foundation` — `/api/v1/auth/me`, `zplly openapi`, static
   serving/security headers, `web/` tooling and OpenAPI type generation, auth
   store/screen, app shell, tests, and CI/release/mise integration.
3. `feature/template-crud-ui` — templates list/detail/create/edit/delete
   screens and component/e2e tests.
4. `feature/printers-jobs-ui` — printer dashboard/actions, jobs list/detail/
   cancel, and polling.
5. `feature/print-ui` — single and batch print forms with dynamic placeholder
   inputs and cut options.

Layers may be adjusted before implementation, but foundation/contract work
stays below screens that depend on it.

## 8. Configuration and CLI (draft)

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
`validate-config`, `openapi` (export/check the deterministic OpenAPI schema for
the frontend contract; requires the `server` extra), and `version`.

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

## 9. Security and privacy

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
  external request and carry no label data. The management UI itself is served
  only same-origin with a self-only CSP and no external fonts/scripts/assets.
  No preview service is called, so label data cannot leave the host; any future
  preview integration must be explicitly opt-in.
- API keys are enforced on all `/api/v1` routes, stored only as hashes, and
  scoped; calibration/test-print require `admin`. Key files and client configs
  holding `api_key` should be mode `0600`; tokens are never logged. TLS
  termination is still expected at a reverse proxy for remote exposure.
- The browser UI keeps the bearer key in memory by default; optional
  `localStorage` persistence is explicit opt-in with a shared-browser warning,
  and forgetting the key or receiving `401` clears both the key and the in-memory
  query cache. The key is only sent in the same-origin `Authorization` header
  (never URLs/logs), with no CORS and no cookies. CSP, React escaping, and the
  absence of untrusted HTML/external scripts are the XSS mitigations; see
  section 7.5 for the full threat model and future HttpOnly-session option.

## 10. Tooling, typing, and tests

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
- **Web UI:** strict TypeScript, type-aware ESLint, Prettier, Vitest/RTL/MSW,
  OpenAPI schema drift checks, and Vite production build; see section 7.3 for
  the exact compiler/lint/test configuration and section 7.7 for CI/release
  integration. Python unit tests use fixture static assets and do not require
  Node; the `web` CI job and distribution build own frontend checks.

## 11. Suggested implementation order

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
   for the management UI. Printer management stays config-file based. (Done on
   `feature/template-metadata-crud`.)
6. **Web UI foundation** — `/api/v1/auth/me`, deterministic `zplly openapi`
   schema export, same-origin static serving/security headers, `web/` tooling
   with strict TypeScript and OpenAPI type generation, browser key auth flow,
   app shell, and CI/release/mise integration. (Current stack layer:
   `feature/web-ui-foundation`.)
7. **Template CRUD UI** — template list/detail/create/edit/delete screens with
   generated request/response types, validation/error display, and tests.
8. **Printers and jobs UI** — printer status/dashboard and maintenance actions,
   job list/detail/cancel with polling.
9. **Print UI** — single and batch print forms with dynamic placeholder fields,
   printer cutter-aware cut options, and job tracking.
10. **Later** — printer CRUD, API-key management UI, an explicitly opt-in
    preview integration, network (TCP 9100) backend, reprint/history features
    if they are still wanted.

## 12. Review decisions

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
   browser-loaded CDN assets are the accepted exception. The management UI
   loads no external assets. Any later preview integration must be explicitly
   opt-in.
6. **Management UI authentication:** use a browser-configured bearer API key
   rather than server-side sessions/cookies/CORS. Keys are kept in memory by
   default; "Remember key on this device" is explicit opt-in to `localStorage`
   with a warning, and forget/401 clears key and query cache. This matches the
   existing API model and is acceptable for a loopback/self-hosted admin tool
   with CSP and no external assets; an HttpOnly session can be added later if
   multi-user account management is introduced.
7. **Frontend architecture:** React + Vite + strictest practical TypeScript,
   ESLint type-aware rules + Prettier, TanStack Query for server state, React
   Router, React Hook Form + Zod, and CSS Modules without a CDN/UI kit. All HTTP
   calls go through the typed fetch client/SDK generated by
   `@hey-api/openapi-ts` from the checked-in FastAPI OpenAPI schema; the schema
   and generated output are drift-checked in CI. Node is a build/dev-only
   dependency; FastAPI serves built assets same-origin.

There are no open design questions blocking implementation. Remaining
unknowns are hardware/runtime behaviours (power cycling, unplugging mid-job,
`O_NONBLOCK` writes, and actual print output), which are part of milestone 3.

## 13. Notes on the reference project

`zpl-rest` is useful for its interaction model: printers and labels are
resources, a print request names a template plus data, and job status is
observable. We keep those ideas and the optional client job reference.

We deliberately diverge on the implementation: no Node/Express runtime, no
JSON-file database, no separate UI/WebSocket server (the React UI is static
assets served by FastAPI), no network-only printer transport, no implicit
Labelary calls, no Mustache engine, and no raw text substitution. `zplly` is a
smaller, typed, single-purpose Python service whose reliability work goes into
the local queue and USB backend instead.
