import type { ErrorResponse } from "./generated/types.gen";

export class ApiError extends Error {
  readonly status: number | null;
  readonly code: string;

  constructor(status: number | null, code: string, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

export function isErrorResponse(value: unknown): value is ErrorResponse {
  if (!isRecord(value)) {
    return false;
  }
  const detail = value["error"];
  if (!isRecord(detail)) {
    return false;
  }
  return typeof detail["code"] === "string" && typeof detail["message"] === "string";
}

export function toApiError(error: unknown, response: Response | undefined): ApiError {
  if (isErrorResponse(error)) {
    return new ApiError(response?.status ?? null, error.error.code, error.error.message);
  }
  if (response !== undefined) {
    return new ApiError(
      response.status,
      "http_error",
      `Request failed with status ${String(response.status)}.`,
    );
  }
  return new ApiError(null, "network_error", "Unable to reach the zplly server.");
}
