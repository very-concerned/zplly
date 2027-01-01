import type { ReactElement } from "react";
import { useState } from "react";
import { Link } from "react-router";

import { ApiError } from "../api/errors";
import { useTemplatesQuery } from "../api/templateQueries";
import { useAuth } from "../auth/authContext";
import { ErrorNotice } from "../components/ErrorNotice";
import { formatSize, formatText } from "../templates/formatting";

export function TemplatesPage(): ReactElement {
  const { identity } = useAuth();
  const isAdmin = identity?.scopes.includes("admin") ?? false;
  const query = useTemplatesQuery();
  const [search, setSearch] = useState("");

  const templates = query.data ?? [];
  const normalizedSearch = search.trim().toLowerCase();
  const filtered =
    normalizedSearch === ""
      ? templates
      : templates.filter((template) => {
          const haystack = [
            template.id,
            template.name,
            template.description ?? "",
            ...template.placeholders,
          ]
            .join(" ")
            .toLowerCase();
          return haystack.includes(normalizedSearch);
        });

  const errorMessage =
    query.error instanceof ApiError ? query.error.message : "Unable to load templates.";

  return (
    <section className="page">
      <div className="page-heading">
        <div>
          <p className="eyebrow">Management</p>
          <h1>Templates</h1>
        </div>
        {isAdmin && (
          <Link className="primary-button button-link" to="/templates/new">
            New template
          </Link>
        )}
      </div>

      <div className="toolbar">
        <label className="search-field" htmlFor="template-search">
          <span className="visually-hidden">Search templates</span>
          <input
            id="template-search"
            type="search"
            placeholder="Search templates, placeholders..."
            value={search}
            onChange={(event) => {
              setSearch(event.target.value);
            }}
          />
        </label>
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
          Loading templates...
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

      {!query.isPending && !query.isError && templates.length === 0 && (
        <div className="panel empty-state">
          <h2>No templates yet</h2>
          <p className="muted">
            {isAdmin
              ? "Create your first ZPL template to start printing labels."
              : "No templates are configured on this server."}
          </p>
          {isAdmin && (
            <Link className="primary-button button-link" to="/templates/new">
              Create template
            </Link>
          )}
        </div>
      )}

      {!query.isPending && !query.isError && templates.length > 0 && (
        <div className="panel table-panel">
          {filtered.length === 0 ? (
            <p className="muted empty-filter">No templates match {JSON.stringify(search)}.</p>
          ) : (
            <div className="table-scroll">
              <table className="data-table">
                <thead>
                  <tr>
                    <th scope="col">ID</th>
                    <th scope="col">Name</th>
                    <th scope="col">Size</th>
                    <th scope="col">Placeholders</th>
                    <th scope="col">Description</th>
                  </tr>
                </thead>
                <tbody>
                  {filtered.map((template) => (
                    <tr key={template.id}>
                      <td>
                        <Link className="table-link" to={`/templates/${template.id}`}>
                          {template.id}
                        </Link>
                      </td>
                      <td>{template.name}</td>
                      <td>{formatSize(template.width_mm, template.height_mm)}</td>
                      <td>
                        {template.placeholders.length === 0 ? (
                          <span className="muted">None</span>
                        ) : (
                          <span className="chip-list">
                            {template.placeholders.map((placeholder) => (
                              <code key={placeholder}>{placeholder}</code>
                            ))}
                          </span>
                        )}
                      </td>
                      <td>{formatText(template.description)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
