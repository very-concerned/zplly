import type { ReactElement } from "react";

import { ApiError } from "../api/errors";
import { usePrintersQuery } from "../api/printerQueries";
import { useAuth } from "../auth/authContext";
import { ErrorNotice } from "../components/ErrorNotice";
import { PrinterCard } from "../components/PrinterCard";

export function PrintersPage(): ReactElement {
  const { identity } = useAuth();
  const isAdmin = identity?.scopes.includes("admin") ?? false;
  const query = usePrintersQuery();

  const errorMessage =
    query.error instanceof ApiError ? query.error.message : "Unable to load printers.";
  const printers = query.data ?? [];

  return (
    <section className="page">
      <div className="page-heading">
        <div>
          <p className="eyebrow">Management</p>
          <h1>Printers</h1>
        </div>
        <button
          type="button"
          className="secondary-button"
          disabled={query.isFetching}
          onClick={() => {
            void query.refetch();
          }}
        >
          {query.isFetching ? "Refreshing..." : "Refresh"}
        </button>
      </div>

      {query.isPending && (
        <p className="loading-message" role="status">
          Loading printers...
        </p>
      )}

      {query.isError && (
        <ErrorNotice
          message={errorMessage}
          onRetry={() => {
            void query.refetch();
          }}
        />
      )}

      {!query.isPending && !query.isError && printers.length === 0 && (
        <div className="panel empty-state">
          <h2>No printers configured</h2>
          <p className="muted">
            Add printers to the server&apos;s <code>zplly.toml</code> configuration and restart it.
          </p>
        </div>
      )}

      {!query.isPending && !query.isError && printers.length > 0 && (
        <div className="printer-grid">
          {printers.map((printer) => (
            <PrinterCard key={printer.id} printer={printer} isAdmin={isAdmin} />
          ))}
        </div>
      )}
    </section>
  );
}
