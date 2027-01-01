import type { ReactElement } from "react";
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router";

import { ApiError } from "../api/errors";
import { useDeleteTemplateMutation, useTemplateQuery } from "../api/templateQueries";
import { useAuth } from "../auth/authContext";
import { ConfirmDialog } from "../components/ConfirmDialog";
import { ErrorNotice } from "../components/ErrorNotice";
import { formatMillimeters, formatSize, formatText } from "../templates/formatting";

export function TemplateDetailPage(): ReactElement {
  const params = useParams();
  const templateId = params["templateId"] ?? "";
  const { identity } = useAuth();
  const isAdmin = identity?.scopes.includes("admin") ?? false;
  const navigate = useNavigate();
  const query = useTemplateQuery(templateId);
  const deleteMutation = useDeleteTemplateMutation();
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  const errorMessage =
    query.error instanceof ApiError ? query.error.message : "Unable to load template.";

  if (query.isPending) {
    return (
      <section className="page">
        <p className="loading-message" role="status">
          Loading template...
        </p>
      </section>
    );
  }

  if (query.isError) {
    return (
      <section className="page">
        <div className="page-heading">
          <div>
            <p className="eyebrow">Templates</p>
            <h1>Template unavailable</h1>
          </div>
        </div>
        <ErrorNotice
          message={errorMessage}
          onRetry={() => {
            void query.refetch();
          }}
        />
        <p>
          <Link className="text-link" to="/templates">
            Back to templates
          </Link>
        </p>
      </section>
    );
  }

  const template = query.data;

  const confirmDelete = (): void => {
    setDeleteError(null);
    deleteMutation.mutate(template.id, {
      onSuccess: () => {
        void navigate("/templates", { replace: true });
      },
      onError: (error) => {
        setDeleteError(error instanceof ApiError ? error.message : "Unable to delete template.");
      },
    });
  };

  return (
    <section className="page">
      <div className="page-heading">
        <div>
          <p className="eyebrow">Template {template.id}</p>
          <h1>{template.name}</h1>
        </div>
        {isAdmin && (
          <div className="button-row">
            <Link className="secondary-button button-link" to={`/templates/${template.id}/edit`}>
              Edit
            </Link>
            <button
              type="button"
              className="danger-button"
              onClick={() => {
                setDeleteError(null);
                setConfirmOpen(true);
              }}
            >
              Delete
            </button>
          </div>
        )}
      </div>

      <p>
        <Link className="text-link" to="/templates">
          ← Back to templates
        </Link>
      </p>

      <div className="panel">
        <h2>Details</h2>
        <dl className="detail-grid">
          <div>
            <dt>ID</dt>
            <dd>
              <code>{template.id}</code>
            </dd>
          </div>
          <div>
            <dt>Name</dt>
            <dd>{template.name}</dd>
          </div>
          <div>
            <dt>Description</dt>
            <dd>{formatText(template.description)}</dd>
          </div>
          <div>
            <dt>Size</dt>
            <dd>{formatSize(template.width_mm, template.height_mm)}</dd>
          </div>
          <div>
            <dt>Gap</dt>
            <dd>{formatMillimeters(template.gap_mm)}</dd>
          </div>
        </dl>
      </div>

      <div className="panel">
        <h2>Placeholders</h2>
        {template.placeholders.length === 0 ? (
          <p className="muted">This template has no placeholders.</p>
        ) : (
          <span className="chip-list">
            {template.placeholders.map((placeholder) => (
              <code key={placeholder}>{`\${${placeholder}}`}</code>
            ))}
          </span>
        )}
      </div>

      <div className="panel">
        <h2>ZPL source</h2>
        <pre className="zpl-source">
          <code>{template.zpl}</code>
        </pre>
      </div>

      {confirmOpen && (
        <ConfirmDialog
          title="Delete template?"
          message={`Delete ${template.id}? This removes its TOML file and cannot be undone.`}
          confirmLabel="Delete template"
          pendingLabel="Deleting..."
          confirmTone="danger"
          isPending={deleteMutation.isPending}
          error={deleteError}
          onConfirm={confirmDelete}
          onCancel={() => {
            setConfirmOpen(false);
            setDeleteError(null);
          }}
        />
      )}
    </section>
  );
}
