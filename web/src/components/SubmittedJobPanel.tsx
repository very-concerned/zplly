import type { ReactElement } from "react";
import { Link } from "react-router";

import { useJobQuery } from "../api/jobQueries";
import { formatStatus } from "../formatting";
import { JobStatusBadge } from "./JobStatusBadge";

interface SubmittedJobPanelProps {
  readonly jobId: string;
}

export function SubmittedJobPanel({ jobId }: SubmittedJobPanelProps): ReactElement {
  const query = useJobQuery(jobId);
  const job = query.data;

  return (
    <div className="panel submitted-job" role="status">
      <h2>Job submitted</h2>
      {job === undefined ? (
        <p className="muted">Loading job status...</p>
      ) : (
        <>
          <p className="submitted-job-line">
            <code>{job.id}</code> <JobStatusBadge status={job.status} />
          </p>
          {job.blocked_reason !== null && (
            <p className="muted">Waiting: {formatStatus(job.blocked_reason)}</p>
          )}
          {job.error !== null && (
            <p className="form-error" role="alert">
              <code>{job.error.code}</code> {job.error.message}
            </p>
          )}
          <Link className="text-link" to={`/jobs/${job.id}`}>
            View job details
          </Link>
        </>
      )}
    </div>
  );
}
