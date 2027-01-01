import type { ReactElement } from "react";
import { useState } from "react";
import { Link, useSearchParams } from "react-router";

import type { JobListQuery } from "../api/client";
import { ApiError } from "../api/errors";
import type { JobResponse, JobStatus } from "../api/generated/types.gen";
import { useCancelJobMutation, useJobsQuery } from "../api/jobQueries";
import { usePrintersQuery } from "../api/printerQueries";
import { useAuth } from "../auth/authContext";
import { ConfirmDialog } from "../components/ConfirmDialog";
import { ErrorNotice } from "../components/ErrorNotice";
import { JobStatusBadge } from "../components/JobStatusBadge";
import { formatDateTime, formatStatus } from "../formatting";

const JOB_STATUSES: readonly JobStatus[] = [
  "queued",
  "sending",
  "completed",
  "unknown",
  "failed",
  "cancelled",
];

function parseJobStatus(value: string): JobStatus | undefined {
  return JOB_STATUSES.find((status) => status === value);
}

export function JobsPage(): ReactElement {
  const { identity } = useAuth();
  const canCancel =
    (identity?.scopes.includes("admin") ?? false) || (identity?.scopes.includes("print") ?? false);
  const [searchParams, setSearchParams] = useSearchParams();
  const printerFilter = searchParams.get("printer") ?? "";
  const statusFilter = parseJobStatus(searchParams.get("status") ?? "") ?? "";
  const query: JobListQuery = { limit: 100 };
  if (printerFilter !== "") {
    query.printer = printerFilter;
  }
  if (statusFilter !== "") {
    query.status = statusFilter;
  }

  const jobsQuery = useJobsQuery(query);
  const printersQuery = usePrintersQuery();
  const cancelMutation = useCancelJobMutation();
  const [cancelTarget, setCancelTarget] = useState<JobResponse | null>(null);
  const [cancelError, setCancelError] = useState<string | null>(null);

  const updateFilter = (key: "printer" | "status", value: string): void => {
    const next = new URLSearchParams(searchParams);
    if (value === "") {
      next.delete(key);
    } else {
      next.set(key, value);
    }
    setSearchParams(next, { replace: true });
  };

  const confirmCancel = (): void => {
    if (cancelTarget === null) {
      return;
    }
    setCancelError(null);
    cancelMutation.mutate(cancelTarget.id, {
      onSuccess: () => {
        setCancelTarget(null);
      },
      onError: (error) => {
        setCancelError(error instanceof ApiError ? error.message : "Unable to cancel job.");
      },
    });
  };

  const errorMessage =
    jobsQuery.error instanceof ApiError ? jobsQuery.error.message : "Unable to load jobs.";
  const jobs = jobsQuery.data ?? [];
  const printers = printersQuery.data ?? [];

  return (
    <section className="page">
      <div className="page-heading">
        <div>
          <p className="eyebrow">Management</p>
          <h1>Jobs</h1>
        </div>
        <button
          type="button"
          className="secondary-button"
          disabled={jobsQuery.isFetching}
          onClick={() => {
            void jobsQuery.refetch();
          }}
        >
          {jobsQuery.isFetching ? "Refreshing..." : "Refresh"}
        </button>
      </div>

      <div className="toolbar filters">
        <div className="field compact-field">
          <label htmlFor="job-printer-filter">Printer</label>
          <select
            id="job-printer-filter"
            value={printerFilter}
            onChange={(event) => {
              updateFilter("printer", event.target.value);
            }}
          >
            <option value="">All printers</option>
            {printers.map((printer) => (
              <option key={printer.id} value={printer.id}>
                {printer.name} ({printer.id})
              </option>
            ))}
            {printerFilter !== "" && !printers.some((printer) => printer.id === printerFilter) && (
              <option value={printerFilter}>{printerFilter}</option>
            )}
          </select>
        </div>
        <div className="field compact-field">
          <label htmlFor="job-status-filter">Status</label>
          <select
            id="job-status-filter"
            value={statusFilter}
            onChange={(event) => {
              updateFilter("status", event.target.value);
            }}
          >
            <option value="">All statuses</option>
            {JOB_STATUSES.map((status) => (
              <option key={status} value={status}>
                {formatStatus(status)}
              </option>
            ))}
          </select>
        </div>
      </div>

      {jobsQuery.isPending && (
        <p className="loading-message" role="status">
          Loading jobs...
        </p>
      )}

      {jobsQuery.isError && (
        <ErrorNotice
          message={errorMessage}
          onRetry={() => {
            void jobsQuery.refetch();
          }}
        />
      )}

      {!jobsQuery.isPending && !jobsQuery.isError && jobs.length === 0 && (
        <div className="panel empty-state">
          <h2>No jobs found</h2>
          <p className="muted">
            {printerFilter !== "" || statusFilter !== ""
              ? "Try changing or clearing the filters."
              : "Queued and recent completed jobs will appear here."}
          </p>
        </div>
      )}

      {!jobsQuery.isPending && !jobsQuery.isError && jobs.length > 0 && (
        <div className="panel table-panel">
          <div className="table-scroll">
            <table className="data-table">
              <thead>
                <tr>
                  <th scope="col">Job</th>
                  <th scope="col">Status</th>
                  <th scope="col">Printer</th>
                  <th scope="col">Template</th>
                  <th scope="col">Reference</th>
                  <th scope="col">Created</th>
                  <th scope="col">Actions</th>
                </tr>
              </thead>
              <tbody>
                {jobs.map((job) => (
                  <tr key={job.id}>
                    <td>
                      <Link className="table-link job-id-link" to={`/jobs/${job.id}`}>
                        {job.id}
                      </Link>
                    </td>
                    <td>
                      <JobStatusBadge status={job.status} />
                      {job.blocked_reason !== null && (
                        <span className="blocked-note">{formatStatus(job.blocked_reason)}</span>
                      )}
                    </td>
                    <td>{job.printer}</td>
                    <td>
                      <code>{job.template}</code>
                      {job.kind === "batch" && (
                        <span className="muted"> · {job.item_count} items</span>
                      )}
                    </td>
                    <td>{job.reference ?? "—"}</td>
                    <td>{formatDateTime(job.created_at)}</td>
                    <td>
                      {canCancel && job.status === "queued" && (
                        <button
                          type="button"
                          className="secondary-button compact-button"
                          onClick={() => {
                            setCancelError(null);
                            setCancelTarget(job);
                          }}
                        >
                          Cancel
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {cancelTarget !== null && (
        <ConfirmDialog
          title="Cancel queued job?"
          message={`Cancel job ${cancelTarget.id} for printer ${cancelTarget.printer}? Cancel only works while the job is still queued.`}
          confirmLabel="Cancel job"
          pendingLabel="Cancelling..."
          confirmTone="danger"
          isPending={cancelMutation.isPending}
          error={cancelError}
          onConfirm={confirmCancel}
          onCancel={() => {
            setCancelTarget(null);
            setCancelError(null);
          }}
        />
      )}
    </section>
  );
}
