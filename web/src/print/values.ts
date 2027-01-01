import type { TemplateSummary } from "../api/generated/types.gen";

export function missingPlaceholderErrors(
  template: TemplateSummary,
  data: Record<string, string>,
): Record<string, string> {
  const errors: Record<string, string> = {};
  for (const placeholder of template.placeholders) {
    const value = data[placeholder] ?? "";
    if (value.trim() === "") {
      errors[placeholder] = "Required.";
    }
  }
  return errors;
}

export function dataForTemplate(
  template: TemplateSummary,
  data: Record<string, string>,
): Record<string, string> {
  const result: Record<string, string> = {};
  for (const placeholder of template.placeholders) {
    result[placeholder] = data[placeholder] ?? "";
  }
  return result;
}

export function withoutKey(errors: Record<string, string>, key: string): Record<string, string> {
  const result: Record<string, string> = {};
  for (const [errorKey, message] of Object.entries(errors)) {
    if (errorKey !== key) {
      result[errorKey] = message;
    }
  }
  return result;
}

export function withoutPrefix(
  errors: Record<string, string>,
  prefix: string,
): Record<string, string> {
  const result: Record<string, string> = {};
  for (const [errorKey, message] of Object.entries(errors)) {
    if (!errorKey.startsWith(prefix)) {
      result[errorKey] = message;
    }
  }
  return result;
}

export function errorsForItem(
  errors: Record<string, string>,
  itemKey: string,
): Record<string, string> {
  const prefix = `${itemKey}:`;
  const result: Record<string, string> = {};
  for (const [errorKey, message] of Object.entries(errors)) {
    if (errorKey.startsWith(prefix)) {
      result[errorKey.slice(prefix.length)] = message;
    }
  }
  return result;
}
