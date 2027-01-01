import { http, HttpResponse } from "msw";
import { setupServer } from "msw/node";

import type {
  AuthIdentityResponse,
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

export const apiUrl = (path: string): string => `${window.location.origin}${path}`;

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
