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
- In-memory FIFO queue per printer; jobs wait while the printer is off or
  unplugged and resume when it comes back.
- REST API, interactive Swagger docs, and `zplly doctor` diagnostics.
- API-key authentication is planned as the next phase; see [`PLAN.md`](./PLAN.md).

## Development

The dev environment is managed with [mise](https://mise.jdx.dev/) and
[uv](https://docs.astral.sh/uv/):

```bash
mise install
mise run setup
mise run check
```

`mise run format`, `mise run lint`, `mise run typecheck`, and `mise run test`
run individual steps. Runtime dependencies are only FastAPI, Uvicorn, and
Pydantic (plus their transitive dependencies); `uv`/`mise` are not required on
the deployment target.

## Configuration

Copy or adapt [`zplly.toml`](./zplly.toml). Relative paths resolve relative to
the config file.

```toml
[server]
host = "127.0.0.1"
port = 8000

[templates]
directory = "templates"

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
```

Queue limits and retention default to the values in `zplly.toml`; unknown keys
and invalid values fail startup. Printers and templates are file-managed and
read-only through the API for now.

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
zpl = '''
^XA
^CI28
^FO40,40^A0N,40,40^FDOrder: ${order_id}^FS
^FO40,100^A0N,40,40^FDName: ${customer_name}^FS
^XZ
'''
```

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

Templates are validated at startup; invalid templates fail fast.

## Running

```bash
uv run zplly validate-config --config zplly.toml
uv run zplly doctor --config zplly.toml
uv run zplly serve --config zplly.toml

# With the server running (in another terminal):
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
  the same printer.
- `calibrate` and `test-print` are clients of the running server (using the
  host/port from the config); the server owns the printer so commands are
  serialized with print jobs. `test-print` accepts `--timeout SECONDS`
  (default 30) for waiting on completion; an offline printer leaves the job
  queued, and the CLI reports the timeout.
- Interactive API docs: <http://127.0.0.1:8000/docs> (and
  `/openapi.json`). Swagger UI loads its own static assets from a CDN; that is
  the only external request, made by the browser. The service itself makes no
  outbound requests and has no preview/external-service integration.

### systemd example (Debian/Raspberry Pi OS)

```ini
[Unit]
Description=zplly ZPL print server
After=local-fs.target

[Service]
User=zplly
Group=lp
WorkingDirectory=/opt/zplly
ExecStart=/opt/zplly/.venv/bin/zplly serve --config /etc/zplly/zplly.toml
Restart=on-failure

[Install]
WantedBy=multi-user.target
```

Install the package into a venv on the target (no `uv`/`mise` required there),
copy the config/templates, and create a dedicated user that is a member of
`lp`.

## REST API

All application endpoints are under `/api/v1`. Errors use
`{"error": {"code": "...", "message": "..."}}`.

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/healthz` | Liveness (printer offline does not make the server unhealthy). |
| `POST` | `/api/v1/print` | Render a template and enqueue a print job (`202`). |
| `GET` | `/api/v1/jobs` | Recent jobs; filters `printer`, `status`; `limit` 1–500 (default 100). |
| `GET` | `/api/v1/jobs/{id}` | Job status and error details. |
| `DELETE` | `/api/v1/jobs/{id}` | Cancel a job while it is still `queued`. |
| `GET` | `/api/v1/printers` | Configured printers with online/offline/error state, queue depth, and media profile. |
| `GET` | `/api/v1/printers/{id}` | One printer. |
| `POST` | `/api/v1/printers/{id}/calibrate` | Apply the media profile and run media calibration (feeds labels). |
| `POST` | `/api/v1/printers/{id}/test-print` | Enqueue a built-in test label sized to the media profile (`202`). |
| `GET` | `/api/v1/templates` | Template summaries and placeholder names. |
| `GET` | `/api/v1/templates/{id}` | Template details including source ZPL. |

### Submit a print job

```bash
curl -X POST http://127.0.0.1:8000/api/v1/print \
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
  "blocked_reason": "printer_offline"
}
```

Poll `GET /api/v1/jobs/{id}` for progress. Rendered ZPL and request data are
not returned by the API and are dropped from memory when a job finishes.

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

- `404`: `printer_not_found`, `template_not_found`, `job_not_found`
- `409`: `job_not_cancellable`, `media_profile_missing`
- `413`: `request_too_large` (HTTP body limit), `rendered_zpl_too_large`
- `422`: `validation_error`, `missing_value`, `invalid_value`
- `429`: `queue_full`
- `502`: `printer_command_failed`
- `503`: `printer_unavailable`

Test-print jobs use the reserved template name `__test_print__`. Calibration is
not a job: it runs only when the printer is online and does not feed into job
history.

## Security and current scope

- The server binds to `127.0.0.1` by default and has **no authentication yet**.
  Do not expose it publicly until API keys are implemented. Calibration and
  test-print endpoints perform physical actions and will require an admin
  scope once API keys exist.
- Request bodies, rendered ZPL, queue sizes, and retained job counts are
  bounded. Labels and job data are not written to logs.
- Template/printer CRUD, web UI, preview, network printers, and API keys are
  planned for later phases; see [`PLAN.md`](./PLAN.md).
