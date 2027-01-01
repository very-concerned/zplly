import { http, HttpResponse } from "msw";
import { setupServer } from "msw/node";

import type {
  AuthIdentityResponse,
  JobResponse,
  PrinterResponse,
  TemplateDetail,
  TemplateSummary,
} from "../api/generated/types.gen";

export const testIdentity: AuthIdentityResponse = {
  name: "admin",
  scopes: ["admin"],
};

export const shippingTemplate: TemplateDetail = {
  id: "shipping",
  name: "Shipping label",
  description: "4 x 6 inch shipping label",
  width_mm: 101.6,
  height_mm: 152.4,
  gap_mm: 3.0,
  placeholders: ["order_id", "customer_name"],
  zpl: "^XA\n^FDOrder: ${order_id}^FS\n^FDCustomer: ${customer_name}^FS\n^XZ\n",
};

export const returnsTemplate: TemplateDetail = {
  id: "returns",
  name: "Returns label",
  description: null,
  width_mm: null,
  height_mm: null,
  gap_mm: null,
  placeholders: [],
  zpl: "^XA^FDReturn label^FS^XZ",
};

export function toSummary(template: TemplateDetail): TemplateSummary {
  return {
    id: template.id,
    name: template.name,
    description: template.description,
    width_mm: template.width_mm,
    height_mm: template.height_mm,
    gap_mm: template.gap_mm,
    placeholders: template.placeholders,
  };
}

export const shippingPrinter: PrinterResponse = {
  id: "shipping",
  name: "Shipping printer",
  status: "online",
  device_path: "/dev/usb/lp0",
  pending_jobs: 1,
  last_seen_at: "2026-01-01T00:00:00Z",
  error: null,
  media: {
    tracking: "gap",
    width_mm: 50.8,
    height_mm: 25.4,
    dpmm: 8,
    gap_mm: 3.0,
    label_top_dots: 0,
    left_shift_dots: 0,
  },
  cutter_enabled: true,
};

export const offlinePrinter: PrinterResponse = {
  id: "warehouse",
  name: "Warehouse printer",
  status: "offline",
  device_path: null,
  pending_jobs: 0,
  last_seen_at: null,
  error: { code: "device_not_found", message: "no matching USB printer found" },
  media: null,
  cutter_enabled: false,
};

export const queuedJob: JobResponse = {
  id: "job-queued",
  status: "queued",
  printer: "shipping",
  template: "shipping",
  reference: "order-1",
  created_at: "2026-01-01T00:00:00Z",
  started_at: null,
  finished_at: null,
  bytes_total: 100,
  bytes_written: null,
  error: null,
  blocked_reason: "printer_offline",
  kind: "print",
  item_count: 1,
};

export const completedJob: JobResponse = {
  id: "job-completed",
  status: "completed",
  printer: "shipping",
  template: "__batch__",
  reference: null,
  created_at: "2026-01-01T00:00:00Z",
  started_at: "2026-01-01T00:00:01Z",
  finished_at: "2026-01-01T00:00:02Z",
  bytes_total: 200,
  bytes_written: 200,
  error: null,
  blocked_reason: null,
  kind: "batch",
  item_count: 2,
};

export const cancelledJob: JobResponse = {
  ...queuedJob,
  status: "cancelled",
  blocked_reason: null,
  finished_at: "2026-01-01T00:00:03Z",
};

export const failedJob: JobResponse = {
  ...completedJob,
  id: "job-failed",
  status: "failed",
  template: "shipping",
  kind: "print",
  item_count: 1,
  bytes_written: 0,
  error: { code: "invalid_write_count", message: "backend reported 0 of 200 bytes written" },
  finished_at: "2026-01-01T00:00:02Z",
};

export const apiUrl = (path: string): string => `${window.location.origin}${path}`;

export function printersListSuccess(
  printers: PrinterResponse[] = [shippingPrinter, offlinePrinter],
): ReturnType<typeof http.get> {
  return http.get(apiUrl("/api/v1/printers"), () => HttpResponse.json(printers));
}

export function jobsListSuccess(
  jobs: JobResponse[] = [queuedJob, completedJob],
): ReturnType<typeof http.get> {
  return http.get(apiUrl("/api/v1/jobs"), () => HttpResponse.json(jobs));
}

export function jobDetailSuccess(job: JobResponse = queuedJob): ReturnType<typeof http.get> {
  return http.get(apiUrl(`/api/v1/jobs/${job.id}`), () => HttpResponse.json(job));
}

export function templatesListSuccess(
  templates: TemplateSummary[] = [toSummary(shippingTemplate), toSummary(returnsTemplate)],
): ReturnType<typeof http.get> {
  return http.get(apiUrl("/api/v1/templates"), () => HttpResponse.json(templates));
}

export function templateDetailSuccess(
  template: TemplateDetail = shippingTemplate,
): ReturnType<typeof http.get> {
  return http.get(apiUrl(`/api/v1/templates/${template.id}`), () => HttpResponse.json(template));
}

export function authMeSuccess(
  identity: AuthIdentityResponse = testIdentity,
): ReturnType<typeof http.get> {
  return http.get(apiUrl("/api/v1/auth/me"), () => HttpResponse.json(identity));
}

export function authMeUnauthorized(): ReturnType<typeof http.get> {
  return http.get(apiUrl("/api/v1/auth/me"), () =>
    HttpResponse.json(
      { error: { code: "unauthorized", message: "missing or invalid API key" } },
      { status: 401 },
    ),
  );
}

export const server = setupServer(
  http.get(apiUrl("/api/v1/templates"), () => HttpResponse.json([])),
);
