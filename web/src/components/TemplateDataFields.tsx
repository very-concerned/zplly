import type { ReactElement } from "react";

import type { TemplateSummary } from "../api/generated/types.gen";

interface TemplateDataFieldsProps {
  readonly template: TemplateSummary;
  readonly values: Record<string, string>;
  readonly errors: Record<string, string>;
  readonly idPrefix: string;
  readonly onChange: (name: string, value: string) => void;
}

export function TemplateDataFields({
  template,
  values,
  errors,
  idPrefix,
  onChange,
}: TemplateDataFieldsProps): ReactElement {
  if (template.placeholders.length === 0) {
    return <p className="muted">This template has no placeholders.</p>;
  }

  return (
    <div className="form-grid">
      {template.placeholders.map((placeholder) => {
        const inputId = `${idPrefix}-${placeholder}`;
        const error = errors[placeholder];
        return (
          <div className="field" key={placeholder}>
            <label htmlFor={inputId}>{placeholder}</label>
            <input
              id={inputId}
              type="text"
              value={values[placeholder] ?? ""}
              aria-invalid={error !== undefined}
              onChange={(event) => {
                onChange(placeholder, event.target.value);
              }}
            />
            {error !== undefined && (
              <p className="field-error" role="alert">
                {error}
              </p>
            )}
          </div>
        );
      })}
    </div>
  );
}
