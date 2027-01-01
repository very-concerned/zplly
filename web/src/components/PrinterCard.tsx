import type { ReactElement } from "react";
import { useState } from "react";
import { Link } from "react-router";

import { ApiError } from "../api/errors";
import type { PrinterResponse } from "../api/generated/types.gen";
import { useCalibratePrinterMutation, useTestPrintMutation } from "../api/printerQueries";
import { formatDateTime, formatStatus } from "../formatting";
import { formatSize } from "../templates/formatting";
import { ConfirmDialog } from "./ConfirmDialog";

type PrinterAction = "calibrate" | "test-print";

interface PrinterCardProps {
  readonly printer: PrinterResponse;
  readonly isAdmin: boolean;
}

interface ActionResult {
  readonly kind: PrinterAction;
  readonly message: string;
  readonly jobId: string | null;
}

function formatOffset(value: number | null): string {
  return value === null ? "—" : `${String(value)} dots`;
}

export function PrinterCard({ printer, isAdmin }: PrinterCardProps): ReactElement {
  const calibrateMutation = useCalibratePrinterMutation();
  const testPrintMutation = useTestPrintMutation();
  const [action, setAction] = useState<PrinterAction | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [actionResult, setActionResult] = useState<ActionResult | null>(null);

  const pending = calibrateMutation.isPending || testPrintMutation.isPending;

  const openAction = (kind: PrinterAction): void => {
    setActionResult(null);
    setActionError(null);
    setAction(kind);
  };

  const confirmAction = (): void => {
    if (action === null) {
      return;
    }
    setActionError(null);
    if (action === "calibrate") {
      calibrateMutation.mutate(printer.id, {
        onSuccess: (result) => {
          setActionResult({
            kind: "calibrate",
            message: `${result.message} (${String(result.bytes_written)} bytes written)`,
            jobId: null,
          });
          setAction(null);
        },
        onError: (error) => {
          setActionError(error instanceof ApiError ? error.message : "Calibration failed.");
        },
      });
    } else {
      testPrintMutation.mutate(printer.id, {
        onSuccess: (job) => {
          setActionResult({
            kind: "test-print",
            message: `Test print job ${job.id} accepted (${formatStatus(job.status)}).`,
            jobId: job.id,
          });
          setAction(null);
        },
        onError: (error) => {
          setActionError(error instanceof ApiError ? error.message : "Test print failed.");
        },
      });
    }
  };

  const media = printer.media;

  return (
    <article className="panel printer-card" aria-labelledby={`printer-name-${printer.id}`}>
      <div className="printer-header">
        <div>
          <p className="eyebrow">Printer {printer.id}</p>
          <h2 id={`printer-name-${printer.id}`}>{printer.name}</h2>
        </div>
        <span className={`status-badge status-${printer.status}`}>
          {formatStatus(printer.status)}
        </span>
      </div>

      <dl className="printer-facts">
        <div>
          <dt>Device</dt>
          <dd>{printer.device_path ?? "—"}</dd>
        </div>
        <div>
          <dt>Pending jobs</dt>
          <dd>{printer.pending_jobs}</dd>
        </div>
        <div>
          <dt>Last seen</dt>
          <dd>{formatDateTime(printer.last_seen_at)}</dd>
        </div>
        <div>
          <dt>Cutter</dt>
          <dd>{printer.cutter_enabled ? "Enabled" : "Not enabled"}</dd>
        </div>
      </dl>

      {printer.error !== null && (
        <p className="printer-error" role="alert">
          <code>{printer.error.code}</code> {printer.error.message}
        </p>
      )}

      <div className="media-block">
        <h3>Media profile</h3>
        {media === null ? (
          <p className="muted">No media profile configured.</p>
        ) : (
          <dl className="detail-grid">
            <div>
              <dt>Size</dt>
              <dd>{formatSize(media.width_mm, media.height_mm)}</dd>
            </div>
            <div>
              <dt>Tracking</dt>
              <dd>{formatStatus(media.tracking)}</dd>
            </div>
            <div>
              <dt>Resolution</dt>
              <dd>{media.dpmm} dpmm</dd>
            </div>
            <div>
              <dt>Gap</dt>
              <dd>{media.gap_mm === null ? "—" : `${String(media.gap_mm)} mm`}</dd>
            </div>
            <div>
              <dt>Label top offset</dt>
              <dd>{formatOffset(media.label_top_dots)}</dd>
            </div>
            <div>
              <dt>Left shift</dt>
              <dd>{formatOffset(media.left_shift_dots)}</dd>
            </div>
          </dl>
        )}
      </div>

      {isAdmin && (
        <div className="button-row printer-actions">
          <button
            type="button"
            className="secondary-button"
            onClick={() => {
              openAction("calibrate");
            }}
          >
            Calibrate
          </button>
          <button
            type="button"
            className="secondary-button"
            onClick={() => {
              openAction("test-print");
            }}
          >
            Test print
          </button>
        </div>
      )}

      {actionResult !== null && (
        <div className="notice success-notice" role="status">
          <p>{actionResult.message}</p>
          {actionResult.jobId !== null && (
            <Link className="text-link" to={`/jobs/${actionResult.jobId}`}>
              View job
            </Link>
          )}
        </div>
      )}

      {action !== null && (
        <ConfirmDialog
          title={action === "calibrate" ? "Calibrate media?" : "Print test label?"}
          message={
            action === "calibrate"
              ? `Calibration applies the media profile for ${printer.name} and feeds 1-4 labels through the printer. Continue?`
              : `Queue the built-in test label for ${printer.name} using its configured media profile?`
          }
          confirmLabel={action === "calibrate" ? "Calibrate" : "Test print"}
          pendingLabel={action === "calibrate" ? "Calibrating..." : "Queuing..."}
          confirmTone="primary"
          isPending={pending}
          error={actionError}
          onConfirm={confirmAction}
          onCancel={() => {
            setAction(null);
            setActionError(null);
          }}
        />
      )}
    </article>
  );
}
