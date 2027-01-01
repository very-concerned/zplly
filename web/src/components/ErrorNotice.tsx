import type { ReactElement } from "react";

interface ErrorNoticeProps {
  readonly message: string;
  readonly onRetry?: () => void;
}

export function ErrorNotice({ message, onRetry }: ErrorNoticeProps): ReactElement {
  return (
    <div className="panel error-notice" role="alert">
      <p>{message}</p>
      {onRetry !== undefined && (
        <button type="button" className="secondary-button" onClick={onRetry}>
          Retry
        </button>
      )}
    </div>
  );
}
