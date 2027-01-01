import type { ReactElement } from "react";
import { useState } from "react";

import { ApiError } from "../api/errors";
import type { JobResponse } from "../api/generated/types.gen";
import { usePrintersQuery } from "../api/printerQueries";
import { useTemplatesQuery } from "../api/templateQueries";
import { ErrorNotice } from "../components/ErrorNotice";
import { SubmittedJobPanel } from "../components/SubmittedJobPanel";
import { BatchPrintForm } from "../print/BatchPrintForm";
import { SinglePrintForm } from "../print/SinglePrintForm";

type PrintMode = "single" | "batch";

export function PrintPage(): ReactElement {
  const templatesQuery = useTemplatesQuery();
  const printersQuery = usePrintersQuery();
  const [mode, setMode] = useState<PrintMode>("single");
  const [lastJob, setLastJob] = useState<JobResponse | null>(null);

  const loading = templatesQuery.isPending || printersQuery.isPending;
  const errorMessage =
    templatesQuery.error instanceof ApiError
      ? templatesQuery.error.message
      : printersQuery.error instanceof ApiError
        ? printersQuery.error.message
        : templatesQuery.isError || printersQuery.isError
          ? "Unable to load print options."
          : null;
  const templates = templatesQuery.data ?? [];
  const printers = printersQuery.data ?? [];
  const ready = !loading && errorMessage === null && templates.length > 0 && printers.length > 0;

  return (
    <section className="page">
      <div className="page-heading">
        <div>
          <p className="eyebrow">Management</p>
          <h1>Print</h1>
        </div>
      </div>

      {loading && (
        <p className="loading-message" role="status">
          Loading print options...
        </p>
      )}

      {!loading && errorMessage !== null && (
        <ErrorNotice
          message={errorMessage}
          onRetry={() => {
            void templatesQuery.refetch();
            void printersQuery.refetch();
          }}
        />
      )}

      {!loading && errorMessage === null && !ready && (
        <div className="panel empty-state">
          <h2>Printing is not available yet</h2>
          <p className="muted">
            {templates.length === 0 && printers.length === 0
              ? "Configure at least one printer and template before printing labels."
              : templates.length === 0
                ? "Create or configure a template before printing labels."
                : "Configure at least one printer before printing labels."}
          </p>
        </div>
      )}

      {ready && (
        <>
          <div className="segmented-control" role="tablist" aria-label="Print mode">
            <button
              type="button"
              role="tab"
              aria-selected={mode === "single"}
              className={mode === "single" ? "segment active" : "segment"}
              onClick={() => {
                setMode("single");
              }}
            >
              Single label
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={mode === "batch"}
              className={mode === "batch" ? "segment active" : "segment"}
              onClick={() => {
                setMode("batch");
              }}
            >
              Batch
            </button>
          </div>

          {lastJob !== null && <SubmittedJobPanel jobId={lastJob.id} />}

          {mode === "single" ? (
            <SinglePrintForm
              printers={printers}
              templates={templates}
              onSubmitted={(job) => {
                setLastJob(job);
              }}
            />
          ) : (
            <BatchPrintForm
              printers={printers}
              templates={templates}
              onSubmitted={(job) => {
                setLastJob(job);
              }}
            />
          )}
        </>
      )}
    </section>
  );
}
