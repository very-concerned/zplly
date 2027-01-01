import type { ReactElement } from "react";

import type { JobStatus } from "../api/generated/types.gen";
import { formatStatus } from "../formatting";

interface JobStatusBadgeProps {
  readonly status: JobStatus;
}

export function JobStatusBadge({ status }: JobStatusBadgeProps): ReactElement {
  return <span className={`status-badge status-${status}`}>{formatStatus(status)}</span>;
}
