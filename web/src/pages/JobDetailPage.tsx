import type { ReactElement } from "react";
import { useState } from "react";
import { Link, useParams } from "react-router";

import { ApiError } from "../api/errors";
import { useCancelJobMutation, useJobQuery } from "../api/jobQueries";
import { useAuth } from "../auth/authContext";
import { ConfirmDialog } from "../components/ConfirmDialog";
import { ErrorNotice } from "../components/ErrorNotice";
import { JobStatusBadge } from "../components/JobStatusBadge";
import { formatBytes, formatDateTime, formatStatus } from "../formatting";

export function JobDetailPage(): ReactElement {
  const params = useParams();
  const jobId = params["jobId"] ?? "";
  const { identity } = useAuth();
  const canCancel =
    (identity?.scopes.includes("admin") ?? false) || (identity?.scopes.includes("print") ?? false);
  const query = useJobQuery(jobId);
  const cancelMutation = useCancelJobMutation();
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [cancelError, setCancelError] = useState<string | null>(null);

  const errorMessage =
    query.error instanceof ApiError ? query.error.message : "Unable to load job.";

  if (query.isPending) {
    return (
      <section className="page">
        <p className="loading-message" role="status">
          Loading job...
        </p>
      </section>
    );
  }

  if (query.isError) {
    return (
      <section className="page">
        <div className="page-heading">
          <div>
            <p className="eyebrow">Jobs</p>
            <h1>Job unavailable</h1>
          </div>
        </div>
        <ErrorNotice
          message={errorMessage}
          onRetry={() => {
            void query.refetch();
          }}
        />
        <p>
          <Link className="text-link" to="/jobs">
            Back to jobs
          </Link>
        </p>
      </section>
    );
  }

  const job = query.data;
  const confirmCancel = (): void => {
    setCancelError(null);
    cancelMutation.mutate(job.id, {
      onSuccess: () => {
        setConfirmOpen(false);
      },
      onError: (error) => {
        setCancelError(error instanceof ApiError ? error.message : "Unable to cancel job.");
      },
    });
  };

  return (
    <section className="page">
      <div className="page-heading">
        <div>
          <p className="eyebrow">Job</p>
          <h1>Job details</h1>
        </div>
        {canCancel && job.status === "queued" && (
          <button
            type="button"
            className="danger-button"
            onClick={() => {
              setCancelError(null);
              setConfirmOpen(true);
            }}
          >
            Cancel job
          </button>
        )}
      </div>

      <p>
        <Link className="text-link" to="/jobs">
          ← Back to jobs
        </Link>
      </p>

      <div className="panel">
        <div className="job-detail-header">
          <code className="job-detail-id">{job.id}</code>
          <JobStatusBadge status={job.status} />
        </div>
        <dl className="detail-grid">
          <div>
            <dt>Printer</dt>
            <dd>{job.printer}</dd>
          </div>
          <div>
            <dt>Template</dt>
            <dd>
              <code>{job.template}</code>
            </dd>
          </div>
          <div>
            <dt>Kind</dt>
            <dd>
              {job.kind}
              {job.kind === "batch" ? ` (${String(job.item_count)} items)` : ""}
            </dd>
          </div>
          <div>
            <dt>Reference</dt>
            <dd>{job.reference ?? "—"}</dd>
          </div>
          <div>
            <dt>Created</dt>
            <dd>{formatDateTime(job.created_at)}</dd>
          </div>
          <div>
            <dt>Started</dt>
            <dd>{formatDateTime(job.started_at)}</dd>
          </div>
          <div>
            <dt>Finished</dt>
            <dd>{formatDateTime(job.finished_at)}</dd>
          </div>
          <div>
            <dt>Progress</dt>
            <dd>{formatBytes(job.bytes_written, job.bytes_total)}</dd>
          </div>
        </dl>
      </div>

      {job.blocked_reason !== null && (
        <div className="panel notice-panel">
          <p>
            This job is waiting: <strong>{formatStatus(job.blocked_reason)}</strong>.
          </p>
        </div>
      )}

      {job.error !== null && (
        <div className="panel error-panel" role="alert">
          <h2>Error</h2>
          <p>
            <code>{job.error.code}</code> {job.error.message}
          </p>
        </div>
      )}

      {confirmOpen && (
        <ConfirmDialog
          title="Cancel queued job?"
          message={`Cancel job ${job.id} for printer ${job.printer}? Cancel only works while the job is still queued.`}
          confirmLabel="Cancel job"
          pendingLabel="Cancelling..."
          confirmTone="danger"
          isPending={cancelMutation.isPending}
          error={cancelError}
          onConfirm={confirmCancel}
          onCancel={() => {
            setConfirmOpen(false);
            setCancelError(null);
          }}
        />
      )}
    </section>
  );
}
