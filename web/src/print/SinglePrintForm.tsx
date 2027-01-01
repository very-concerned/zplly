import { zodResolver } from "@hookform/resolvers/zod";
import type { ReactElement } from "react";
import { useState } from "react";
import { useForm, useWatch } from "react-hook-form";
import { z } from "zod";

import { ApiError } from "../api/errors";
import type { JobResponse, PrinterResponse, TemplateSummary } from "../api/generated/types.gen";
import type { PrintRequest } from "../api/generated/types.gen";
import { useSubmitPrintMutation } from "../api/printQueries";
import { TemplateDataFields } from "../components/TemplateDataFields";
import { dataForTemplate, missingPlaceholderErrors, withoutKey } from "./values";

const singlePrintSchema = z.object({
  printer: z.string().min(1, "Select a printer."),
  template: z.string().min(1, "Select a template."),
  reference: z.string(),
  cut: z.boolean(),
});

type SinglePrintValues = z.infer<typeof singlePrintSchema>;

interface SinglePrintFormProps {
  readonly printers: readonly PrinterResponse[];
  readonly templates: readonly TemplateSummary[];
  readonly onSubmitted: (job: JobResponse) => void;
}

export function SinglePrintForm({
  printers,
  templates,
  onSubmitted,
}: SinglePrintFormProps): ReactElement {
  const submitMutation = useSubmitPrintMutation();
  const [data, setData] = useState<Record<string, string>>({});
  const [dataErrors, setDataErrors] = useState<Record<string, string>>({});
  const [serverError, setServerError] = useState<string | null>(null);
  const {
    control,
    register,
    handleSubmit,
    setValue,
    formState: { errors, isSubmitting },
  } = useForm<SinglePrintValues>({
    resolver: zodResolver(singlePrintSchema),
    defaultValues: {
      printer: "",
      template: "",
      reference: "",
      cut: false,
    },
  });

  const printerId = useWatch({ control, name: "printer" });
  const templateId = useWatch({ control, name: "template" });
  const selectedPrinter = printers.find((printer) => printer.id === printerId);
  const selectedTemplate = templates.find((template) => template.id === templateId);
  const canCut = selectedPrinter?.cutter_enabled ?? false;
  const pending = isSubmitting || submitMutation.isPending;

  const handlePrinterChange = (nextId: string): void => {
    setValue("printer", nextId, { shouldDirty: true, shouldValidate: true });
    const nextPrinter = printers.find((printer) => printer.id === nextId);
    if (nextPrinter?.cutter_enabled !== true) {
      setValue("cut", false);
    }
  };

  const handleTemplateChange = (nextId: string): void => {
    setValue("template", nextId, { shouldDirty: true, shouldValidate: true });
    setData({});
    setDataErrors({});
  };

  const handleFieldChange = (name: string, value: string): void => {
    setData((current) => ({ ...current, [name]: value }));
    setDataErrors((current) => withoutKey(current, name));
  };

  const submit = handleSubmit(async (values): Promise<void> => {
    setServerError(null);
    const template = templates.find((item) => item.id === values.template);
    if (template === undefined) {
      setDataErrors({});
      return;
    }
    const placeholderErrors = missingPlaceholderErrors(template, data);
    setDataErrors(placeholderErrors);
    if (Object.keys(placeholderErrors).length > 0) {
      return;
    }
    const payload: PrintRequest = {
      printer: values.printer,
      template: values.template,
      data: dataForTemplate(template, data),
      cut: canCut && values.cut,
    };
    const reference = values.reference.trim();
    if (reference !== "") {
      payload.reference = reference;
    }
    try {
      const job = await submitMutation.mutateAsync(payload);
      onSubmitted(job);
    } catch (error) {
      setServerError(error instanceof ApiError ? error.message : "Unable to submit print job.");
    }
  });

  return (
    <form
      className="panel print-form"
      noValidate
      onSubmit={(event) => {
        void submit(event);
      }}
    >
      <div className="form-grid">
        <div className="field">
          <label htmlFor="single-printer">Printer</label>
          <select
            id="single-printer"
            value={printerId}
            aria-invalid={errors.printer !== undefined}
            onChange={(event) => {
              handlePrinterChange(event.target.value);
            }}
          >
            <option value="">Select a printer...</option>
            {printers.map((printer) => (
              <option key={printer.id} value={printer.id}>
                {printer.name} ({printer.id})
              </option>
            ))}
          </select>
          {errors.printer?.message !== undefined && (
            <p className="field-error" role="alert">
              {errors.printer.message}
            </p>
          )}
        </div>

        <div className="field">
          <label htmlFor="single-template">Template</label>
          <select
            id="single-template"
            value={templateId}
            aria-invalid={errors.template !== undefined}
            onChange={(event) => {
              handleTemplateChange(event.target.value);
            }}
          >
            <option value="">Select a template...</option>
            {templates.map((template) => (
              <option key={template.id} value={template.id}>
                {template.name} ({template.id})
              </option>
            ))}
          </select>
          {errors.template?.message !== undefined && (
            <p className="field-error" role="alert">
              {errors.template.message}
            </p>
          )}
        </div>
      </div>

      <div className="field">
        <label htmlFor="single-reference">Reference (optional)</label>
        <input
          id="single-reference"
          type="text"
          maxLength={256}
          placeholder="For example order-1234"
          {...register("reference")}
        />
      </div>

      <div className="print-data-section">
        <h2>Label data</h2>
        {selectedTemplate === undefined ? (
          <p className="muted">Select a template to enter placeholder values.</p>
        ) : (
          <TemplateDataFields
            template={selectedTemplate}
            values={data}
            errors={dataErrors}
            idPrefix="single-data"
            onChange={handleFieldChange}
          />
        )}
      </div>

      {selectedPrinter !== undefined && canCut && (
        <label className="checkbox-row" htmlFor="single-cut">
          <input id="single-cut" type="checkbox" {...register("cut")} />
          <span>Cut after label</span>
        </label>
      )}
      {selectedPrinter !== undefined && !canCut && (
        <p className="hint">
          Cutting is not available for this printer (enable <code>[printers.cutter]</code>).
        </p>
      )}

      {serverError !== null && (
        <p className="form-error" role="alert">
          {serverError}
        </p>
      )}

      <div className="button-row">
        <button type="submit" className="primary-button" disabled={pending}>
          {pending ? "Submitting..." : "Print label"}
        </button>
      </div>
    </form>
  );
}
