import type { ReactElement } from "react";

interface PlaceholderPageProps {
  readonly title: string;
  readonly description: string;
}

export function PlaceholderPage({ title, description }: PlaceholderPageProps): ReactElement {
  return (
    <section className="page">
      <div className="page-heading">
        <div>
          <p className="eyebrow">Management</p>
          <h1>{title}</h1>
        </div>
      </div>
      <div className="panel placeholder-panel">
        <p>{description}</p>
        <p className="muted">
          The API contract and authenticated app shell are in place; this screen is the next stack
          layer.
        </p>
      </div>
    </section>
  );
}
