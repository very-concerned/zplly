import { zodResolver } from "@hookform/resolvers/zod";
import type { ReactElement } from "react";
import { useState } from "react";
import { useForm, useWatch } from "react-hook-form";
import { z } from "zod";

import { ApiError } from "../api/errors";
import type {
  BatchItemRequest,
  BatchPrintRequest,
  JobResponse,
  PrinterResponse,
  TemplateSummary,
} from "../api/generated/types.gen";
import { useSubmitBatchMutation } from "../api/printQueries";
import { TemplateDataFields } from "../components/TemplateDataFields";
import {
  dataForTemplate,
  errorsForItem,
  missingPlaceholderErrors,
  withoutKey,
  withoutPrefix,
} from "./values";

const batchHeaderSchema = z.object({
  printer: z.string().min(1, "Select a printer."),
  reference: z.string(),
  cut: z.boolean(),
});

type BatchHeaderValues = z.infer<typeof batchHeaderSchema>;

interface BatchItemDraft {
  readonly key: string;
  readonly template: string;
  readonly data: Record<string, string>;
}

interface BatchPrintFormProps {
  readonly printers: readonly PrinterResponse[];
  readonly templates: readonly TemplateSummary[];
  readonly onSubmitted: (job: JobResponse) => void;
}

const MAX_BATCH_ITEMS = 100;

export function BatchPrintForm({
  printers,
  templates,
  onSubmitted,
}: BatchPrintFormProps): ReactElement {
  const submitMutation = useSubmitBatchMutation();
  const [items, setItems] = useState<BatchItemDraft[]>([{ key: "item-1", template: "", data: {} }]);
  const [nextKey, setNextKey] = useState(2);
  const [itemErrors, setItemErrors] = useState<Record<string, string>>({});
  const [dataErrors, setDataErrors] = useState<Record<string, string>>({});
  const [serverError, setServerError] = useState<string | null>(null);
  const {
    control,
    register,
    handleSubmit,
    setValue,
    formState: { errors, isSubmitting },
  } = useForm<BatchHeaderValues>({
    resolver: zodResolver(batchHeaderSchema),
    defaultValues: {
      printer: "",
      reference: "",
      cut: false,
    },
  });

  const printerId = useWatch({ control, name: "printer" });
  const selectedPrinter = printers.find((printer) => printer.id === printerId);
  const canCut = selectedPrinter?.cutter_enabled ?? false;
  const pending = isSubmitting || submitMutation.isPending;

  const handlePrinterChange = (nextId: string): void => {
    setValue("printer", nextId, { shouldDirty: true, shouldValidate: true });
    const nextPrinter = printers.find((printer) => printer.id === nextId);
    if (nextPrinter?.cutter_enabled !== true) {
      setValue("cut", false);
    }
  };

  const updateItemTemplate = (key: string, templateId: string): void => {
    setItems((current) =>
      current.map((item) =>
        item.key === key ? { ...item, template: templateId, data: {} } : item,
      ),
    );
    setItemErrors((current) => withoutKey(current, key));
    setDataErrors((current) => withoutPrefix(current, `${key}:`));
  };

  const updateItemData = (key: string, placeholder: string, value: string): void => {
    setItems((current) =>
      current.map((item) =>
        item.key === key ? { ...item, data: { ...item.data, [placeholder]: value } } : item,
      ),
    );
    setDataErrors((current) => withoutKey(current, `${key}:${placeholder}`));
  };

  const addItem = (): void => {
    if (items.length >= MAX_BATCH_ITEMS) {
      return;
    }
    setItems((current) => [...current, { key: `item-${String(nextKey)}`, template: "", data: {} }]);
    setNextKey((current) => current + 1);
  };

  const removeItem = (key: string): void => {
    if (items.length <= 1) {
      return;
    }
    setItems((current) => current.filter((item) => item.key !== key));
    setItemErrors((current) => withoutKey(current, key));
    setDataErrors((current) => withoutPrefix(current, `${key}:`));
  };

  const moveItem = (index: number, delta: -1 | 1): void => {
    const target = index + delta;
    if (target < 0 || target >= items.length) {
      return;
    }
    setItems((current) => {
      const next = [...current];
      const moved = next[index];
      const displaced = next[target];
      if (moved === undefined || displaced === undefined) {
        return current;
      }
      next[index] = displaced;
      next[target] = moved;
      return next;
    });
  };

  const submit = handleSubmit(async (values): Promise<void> => {
    setServerError(null);
    const nextItemErrors: Record<string, string> = {};
    const nextDataErrors: Record<string, string> = {};
    const requestItems: BatchItemRequest[] = [];

    for (const item of items) {
      if (item.template === "") {
        nextItemErrors[item.key] = "Select a template.";
        continue;
      }
      const template = templates.find((entry) => entry.id === item.template);
      if (template === undefined) {
        nextItemErrors[item.key] = "Select a valid template.";
        continue;
      }
      const placeholderErrors = missingPlaceholderErrors(template, item.data);
      for (const [placeholder, message] of Object.entries(placeholderErrors)) {
        nextDataErrors[`${item.key}:${placeholder}`] = message;
      }
      requestItems.push({
        template: item.template,
        data: dataForTemplate(template, item.data),
      });
    }

    setItemErrors(nextItemErrors);
    setDataErrors(nextDataErrors);
    if (Object.keys(nextItemErrors).length > 0 || Object.keys(nextDataErrors).length > 0) {
      return;
    }

    const payload: BatchPrintRequest = {
      printer: values.printer,
      items: requestItems,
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
      setServerError(error instanceof ApiError ? error.message : "Unable to submit print batch.");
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
          <label htmlFor="batch-printer">Printer</label>
          <select
            id="batch-printer"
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
          <label htmlFor="batch-reference">Reference (optional)</label>
          <input
            id="batch-reference"
            type="text"
            maxLength={256}
            placeholder="For example batch-1234"
            {...register("reference")}
          />
        </div>
      </div>

      {selectedPrinter !== undefined && canCut && (
        <label className="checkbox-row" htmlFor="batch-cut">
          <input id="batch-cut" type="checkbox" {...register("cut")} />
          <span>Cut once after final label</span>
        </label>
      )}
      {selectedPrinter !== undefined && !canCut && (
        <p className="hint">
          Cutting is not available for this printer (enable <code>[printers.cutter]</code>).
        </p>
      )}

      <div className="batch-items-header">
        <h2>Batch items</h2>
        <span className="muted">
          {items.length} / {MAX_BATCH_ITEMS} items
        </span>
      </div>

      <div className="batch-items">
        {items.map((item, index) => {
          const template = templates.find((entry) => entry.id === item.template);
          const itemError = itemErrors[item.key];
          return (
            <fieldset key={item.key} className="batch-item">
              <legend>Item {index + 1}</legend>
              <div className="batch-item-top">
                <div className="field">
                  <label htmlFor={`batch-template-${item.key}`}>Template</label>
                  <select
                    id={`batch-template-${item.key}`}
                    value={item.template}
                    onChange={(event) => {
                      updateItemTemplate(item.key, event.target.value);
                    }}
                  >
                    <option value="">Select a template...</option>
                    {templates.map((entry) => (
                      <option key={entry.id} value={entry.id}>
                        {entry.name} ({entry.id})
                      </option>
                    ))}
                  </select>
                  {itemError !== undefined && (
                    <p className="field-error" role="alert">
                      {itemError}
                    </p>
                  )}
                </div>
                <div className="button-row batch-item-actions">
                  <button
                    type="button"
                    className="secondary-button compact-button"
                    disabled={index === 0}
                    onClick={() => {
                      moveItem(index, -1);
                    }}
                  >
                    Move up
                  </button>
                  <button
                    type="button"
                    className="secondary-button compact-button"
                    disabled={index === items.length - 1}
                    onClick={() => {
                      moveItem(index, 1);
                    }}
                  >
                    Move down
                  </button>
                  <button
                    type="button"
                    className="secondary-button compact-button"
                    disabled={items.length <= 1}
                    onClick={() => {
                      removeItem(item.key);
                    }}
                  >
                    Remove
                  </button>
                </div>
              </div>
              {template === undefined ? (
                <p className="muted">Select a template to enter placeholder values.</p>
              ) : (
                <TemplateDataFields
                  template={template}
                  values={item.data}
                  errors={errorsForItem(dataErrors, item.key)}
                  idPrefix={`batch-data-${item.key}`}
                  onChange={(name, value) => {
                    updateItemData(item.key, name, value);
                  }}
                />
              )}
            </fieldset>
          );
        })}
      </div>

      <div>
        <button
          type="button"
          className="secondary-button"
          disabled={items.length >= MAX_BATCH_ITEMS}
          onClick={addItem}
        >
          Add item
        </button>
      </div>

      {serverError !== null && (
        <p className="form-error" role="alert">
          {serverError}
        </p>
      )}

      <div className="button-row">
        <button type="submit" className="primary-button" disabled={pending}>
          {pending ? "Submitting..." : "Print batch"}
        </button>
      </div>
    </form>
  );
}
