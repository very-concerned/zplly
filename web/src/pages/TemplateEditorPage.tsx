import { zodResolver } from "@hookform/resolvers/zod";
import type { ReactElement } from "react";
import { useEffect, useState } from "react";
import { useForm } from "react-hook-form";
import { Link, useNavigate, useParams } from "react-router";
import { z } from "zod";

import { ApiError } from "../api/errors";
import {
  useCreateTemplateMutation,
  useTemplateQuery,
  useUpdateTemplateMutation,
} from "../api/templateQueries";
import { ErrorNotice } from "../components/ErrorNotice";

function optionalNumberField(label: string, allowZero: boolean): z.ZodString {
  return z
    .string()
    .trim()
    .refine(
      (value) => {
        if (value === "") {
          return true;
        }
        const parsed = Number(value);
        if (!Number.isFinite(parsed)) {
          return false;
        }
        return allowZero ? parsed >= 0 : parsed > 0;
      },
      {
        error: allowZero
          ? `${label} must be a finite number greater than or equal to 0.`
          : `${label} must be a finite number greater than 0.`,
      },
    );
}

const templateFormSchema = z.object({
  id: z
    .string()
    .trim()
    .min(1, "Enter a template ID.")
    .max(64, "Template ID must be at most 64 characters.")
    .regex(
      /^[a-z0-9][a-z0-9_-]*$/,
      "Use lowercase letters, digits, '-' or '_', starting with a letter or digit.",
    ),
  name: z.string(),
  description: z.string(),
  widthMm: optionalNumberField("Width", false),
  heightMm: optionalNumberField("Height", false),
  gapMm: optionalNumberField("Gap", true),
  zpl: z
    .string()
    .min(1, "Enter ZPL.")
    .refine((value) => value.trim() !== "", "ZPL must not be empty."),
});

type TemplateFormValues = z.infer<typeof templateFormSchema>;

interface FieldErrorProps {
  readonly message: string | undefined;
}

function FieldError({ message }: FieldErrorProps): ReactElement | null {
  if (message === undefined) {
    return null;
  }
  return (
    <p className="field-error" role="alert">
      {message}
    </p>
  );
}

function parseOptionalNumber(value: string): number | null {
  const trimmed = value.trim();
  return trimmed === "" ? null : Number(trimmed);
}

export function TemplateEditorPage(): ReactElement {
  const params = useParams();
  const templateId = params["templateId"] ?? "";
  const isEdit = templateId !== "";
  const navigate = useNavigate();
  const existingQuery = useTemplateQuery(templateId);
  const createMutation = useCreateTemplateMutation();
  const updateMutation = useUpdateTemplateMutation(templateId);
  const [serverError, setServerError] = useState<string | null>(null);

  const {
    register,
    handleSubmit,
    reset,
    formState: { errors, isSubmitting },
  } = useForm<TemplateFormValues>({
    resolver: zodResolver(templateFormSchema),
    defaultValues: {
      id: "",
      name: "",
      description: "",
      widthMm: "",
      heightMm: "",
      gapMm: "",
      zpl: "^XA\n\n^XZ\n",
    },
  });

  const existingTemplate = existingQuery.data;
  useEffect(() => {
    if (isEdit && existingTemplate !== undefined) {
      reset({
        id: existingTemplate.id,
        name: existingTemplate.name,
        description: existingTemplate.description ?? "",
        widthMm: existingTemplate.width_mm === null ? "" : String(existingTemplate.width_mm),
        heightMm: existingTemplate.height_mm === null ? "" : String(existingTemplate.height_mm),
        gapMm: existingTemplate.gap_mm === null ? "" : String(existingTemplate.gap_mm),
        zpl: existingTemplate.zpl,
      });
    }
  }, [existingTemplate, isEdit, reset]);

  const submit = handleSubmit(async (values): Promise<void> => {
    setServerError(null);
    const common = {
      name: values.name.trim() === "" ? null : values.name.trim(),
      description: values.description.trim() === "" ? null : values.description,
      width_mm: parseOptionalNumber(values.widthMm),
      height_mm: parseOptionalNumber(values.heightMm),
      gap_mm: parseOptionalNumber(values.gapMm),
      zpl: values.zpl,
    };
    try {
      if (isEdit) {
        const saved = await updateMutation.mutateAsync(common);
        void navigate(`/templates/${saved.id}`, { replace: true });
      } else {
        const saved = await createMutation.mutateAsync({ ...common, id: values.id });
        void navigate(`/templates/${saved.id}`, { replace: true });
      }
    } catch (error) {
      setServerError(error instanceof ApiError ? error.message : "Unable to save the template.");
    }
  });

  if (isEdit && existingQuery.isPending) {
    return (
      <section className="page">
        <p className="loading-message" role="status">
          Loading template...
        </p>
      </section>
    );
  }

  if (isEdit && existingQuery.isError) {
    const message =
      existingQuery.error instanceof ApiError
        ? existingQuery.error.message
        : "Unable to load template.";
    return (
      <section className="page">
        <div className="page-heading">
          <div>
            <p className="eyebrow">Templates</p>
            <h1>Template unavailable</h1>
          </div>
        </div>
        <ErrorNotice message={message} />
        <p>
          <Link className="text-link" to="/templates">
            Back to templates
          </Link>
        </p>
      </section>
    );
  }

  const pending = isSubmitting || createMutation.isPending || updateMutation.isPending;

  return (
    <section className="page">
      <div className="page-heading">
        <div>
          <p className="eyebrow">Templates</p>
          <h1>{isEdit ? `Edit ${existingTemplate?.name ?? templateId}` : "New template"}</h1>
        </div>
      </div>

      <p>
        <Link className="text-link" to={isEdit ? `/templates/${templateId}` : "/templates"}>
          ← {isEdit ? "Back to template" : "Back to templates"}
        </Link>
      </p>

      <form
        className="panel template-form"
        noValidate
        onSubmit={(event) => {
          void submit(event);
        }}
      >
        <div className="field">
          <label htmlFor="template-id">Template ID</label>
          <input
            id="template-id"
            type="text"
            autoComplete="off"
            spellCheck={false}
            readOnly={isEdit}
            aria-invalid={errors.id !== undefined}
            {...register("id")}
          />
          <p className="hint">
            {isEdit
              ? "The template ID comes from its TOML filename and cannot be changed."
              : "Lowercase letters, digits, '-' or '_' (for example shipping). Saved as <id>.toml."}
          </p>
          <FieldError message={errors.id?.message} />
        </div>

        <div className="field">
          <label htmlFor="template-name">Name</label>
          <input
            id="template-name"
            type="text"
            placeholder="Defaults to the template ID"
            {...register("name")}
          />
          <FieldError message={errors.name?.message} />
        </div>

        <div className="field">
          <label htmlFor="template-description">Description</label>
          <textarea id="template-description" rows={2} {...register("description")} />
          <FieldError message={errors.description?.message} />
        </div>

        <div className="form-grid">
          <div className="field">
            <label htmlFor="template-width">Width (mm)</label>
            <input
              id="template-width"
              type="number"
              step="any"
              min="0"
              placeholder="Optional"
              aria-invalid={errors.widthMm !== undefined}
              {...register("widthMm")}
            />
            <FieldError message={errors.widthMm?.message} />
          </div>
          <div className="field">
            <label htmlFor="template-height">Height (mm)</label>
            <input
              id="template-height"
              type="number"
              step="any"
              min="0"
              placeholder="Optional"
              aria-invalid={errors.heightMm !== undefined}
              {...register("heightMm")}
            />
            <FieldError message={errors.heightMm?.message} />
          </div>
          <div className="field">
            <label htmlFor="template-gap">Gap (mm)</label>
            <input
              id="template-gap"
              type="number"
              step="any"
              min="0"
              placeholder="Optional"
              aria-invalid={errors.gapMm !== undefined}
              {...register("gapMm")}
            />
            <FieldError message={errors.gapMm?.message} />
          </div>
        </div>

        <div className="field">
          <label htmlFor="template-zpl">ZPL source</label>
          <textarea
            id="template-zpl"
            className="mono-textarea"
            rows={14}
            spellCheck={false}
            aria-invalid={errors.zpl !== undefined}
            {...register("zpl")}
          />
          <p className="hint">
            Include one <code>^XA</code> ... <code>^XZ</code> label. Placeholders use{" "}
            <code>{"${name}"}</code> inside field data.
          </p>
          <FieldError message={errors.zpl?.message} />
        </div>

        {serverError !== null && (
          <p className="form-error" role="alert">
            {serverError}
          </p>
        )}

        <div className="button-row">
          <button type="submit" className="primary-button" disabled={pending}>
            {pending ? "Saving..." : isEdit ? "Save template" : "Create template"}
          </button>
          <Link
            className="secondary-button button-link"
            to={isEdit ? `/templates/${templateId}` : "/templates"}
          >
            Cancel
          </Link>
        </div>
      </form>
    </section>
  );
}
