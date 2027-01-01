import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it } from "vitest";

import { App } from "../App";
import type { TemplateDetail } from "../api/generated/types.gen";
import {
  apiUrl,
  authMeSuccess,
  server,
  shippingTemplate,
  templateDetailSuccess,
  templatesListSuccess,
  testIdentity,
} from "../test/server";

const STORAGE_KEY = "zplly.ui.apiKey.v1";

beforeAll(() => {
  server.listen({ onUnhandledFrame: "error" });
});

afterEach(() => {
  server.resetHandlers();
});

afterAll(() => {
  server.close();
});

beforeEach(() => {
  window.history.replaceState({}, "", "/");
});

function renderAuthenticatedAt(path: string): void {
  window.localStorage.setItem(STORAGE_KEY, "zplly_test_key");
  window.history.replaceState({}, "", path);
  render(<App />);
}

describe("template management", () => {
  it("lists templates, shows metadata and placeholders, and filters by search", async () => {
    server.use(authMeSuccess(), templatesListSuccess());
    renderAuthenticatedAt("/templates");

    expect(await screen.findByRole("heading", { name: "Templates", level: 1 })).toBeInTheDocument();
    expect(await screen.findByRole("link", { name: "shipping" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "New template" })).toBeInTheDocument();
    const shippingRow = screen.getByRole("row", { name: /shipping/ });
    expect(within(shippingRow).getByText("Shipping label")).toBeInTheDocument();
    expect(within(shippingRow).getByText("101.6 × 152.4 mm")).toBeInTheDocument();
    expect(within(shippingRow).getByText("order_id")).toBeInTheDocument();
    expect(within(shippingRow).getByText("customer_name")).toBeInTheDocument();
    expect(within(shippingRow).getByText("4 x 6 inch shipping label")).toBeInTheDocument();

    const returnsRow = screen.getByRole("row", { name: /returns/ });
    expect(within(returnsRow).getAllByText("—")).toHaveLength(2);
    expect(within(returnsRow).getByText("None")).toBeInTheDocument();

    const user = userEvent.setup();
    await user.type(screen.getByLabelText("Search templates"), "returns");
    expect(screen.queryByRole("link", { name: "shipping" })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "returns" })).toBeInTheDocument();
  });

  it("hides admin controls for read-only keys", async () => {
    server.use(authMeSuccess({ name: "reader", scopes: ["read"] }), templatesListSuccess());
    renderAuthenticatedAt("/templates");

    expect(await screen.findByRole("heading", { name: "Templates", level: 1 })).toBeInTheDocument();
    expect(await screen.findByRole("link", { name: "shipping" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "New template" })).not.toBeInTheDocument();
  });

  it("shows template details and hides edit/delete for read-only keys", async () => {
    server.use(authMeSuccess({ name: "reader", scopes: ["read"] }), templateDetailSuccess());
    renderAuthenticatedAt("/templates/shipping");

    expect(
      await screen.findByRole("heading", { name: "Shipping label", level: 1 }),
    ).toBeInTheDocument();
    expect(screen.getByText("101.6 × 152.4 mm")).toBeInTheDocument();
    expect(screen.getByText("3 mm")).toBeInTheDocument();
    expect(screen.getByText("${order_id}")).toBeInTheDocument();
    expect(screen.getByText("${customer_name}")).toBeInTheDocument();
    expect(screen.getByText(/Order: \$\{order_id\}/)).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Edit" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Delete" })).not.toBeInTheDocument();
  });

  it("blocks template editing routes without the admin scope", async () => {
    server.use(authMeSuccess({ name: "reader", scopes: ["read"] }));
    renderAuthenticatedAt("/templates/shipping/edit");

    expect(
      await screen.findByRole("heading", { name: "Admin scope required" }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Save template" })).not.toBeInTheDocument();
  });

  it("confirms and performs template deletion", async () => {
    let deletedPath = "";
    server.use(
      authMeSuccess(testIdentity),
      templateDetailSuccess(),
      templatesListSuccess(),
      http.delete(apiUrl("/api/v1/templates/shipping"), ({ request }) => {
        deletedPath = new URL(request.url).pathname;
        return new HttpResponse(null, { status: 204 });
      }),
    );
    renderAuthenticatedAt("/templates/shipping");
    const user = userEvent.setup();

    expect(
      await screen.findByRole("heading", { name: "Shipping label", level: 1 }),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Edit" })).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Delete" }));
    const dialog = await screen.findByRole("dialog", { name: "Delete template?" });
    expect(within(dialog).getByText(/removes its TOML file/)).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(deletedPath).toBe("");

    await user.click(screen.getByRole("button", { name: "Delete" }));
    await user.click(screen.getByRole("button", { name: "Delete template" }));
    expect(await screen.findByRole("heading", { name: "Templates", level: 1 })).toBeInTheDocument();
    await waitFor(() => {
      expect(deletedPath).toBe("/api/v1/templates/shipping");
    });
  });

  it("creates a template with metadata and navigates to its detail", async () => {
    let capturedBody: unknown;
    const created: TemplateDetail = {
      id: "asset",
      name: "Asset tag",
      description: "Small asset label",
      width_mm: 50.8,
      height_mm: 25.4,
      gap_mm: 3,
      placeholders: ["asset_id"],
      zpl: "^XA^FD${asset_id}^FS^XZ",
    };
    server.use(
      authMeSuccess(),
      http.post(apiUrl("/api/v1/templates"), async ({ request }) => {
        capturedBody = await request.json();
        return HttpResponse.json(created, { status: 201 });
      }),
    );
    renderAuthenticatedAt("/templates/new");
    const user = userEvent.setup();

    expect(
      await screen.findByRole("heading", { name: "New template", level: 1 }),
    ).toBeInTheDocument();
    await user.type(screen.getByLabelText("Template ID"), "asset");
    await user.type(screen.getByLabelText("Name"), "Asset tag");
    await user.type(screen.getByLabelText("Description"), "Small asset label");
    await user.type(screen.getByLabelText("Width (mm)"), "50.8");
    await user.type(screen.getByLabelText("Height (mm)"), "25.4");
    await user.type(screen.getByLabelText("Gap (mm)"), "3");
    fireEvent.change(screen.getByLabelText("ZPL source"), {
      target: { value: "^XA^FD${asset_id}^FS^XZ" },
    });
    await user.click(screen.getByRole("button", { name: "Create template" }));

    expect(await screen.findByRole("heading", { name: "Asset tag", level: 1 })).toBeInTheDocument();
    expect(window.location.pathname).toBe("/templates/asset");
    expect(capturedBody).toEqual({
      id: "asset",
      name: "Asset tag",
      description: "Small asset label",
      width_mm: 50.8,
      height_mm: 25.4,
      gap_mm: 3,
      zpl: "^XA^FD${asset_id}^FS^XZ",
    });
  });

  it("validates locally and surfaces server validation errors without losing input", async () => {
    let postCalls = 0;
    server.use(
      authMeSuccess(),
      http.post(apiUrl("/api/v1/templates"), () => {
        postCalls += 1;
        return HttpResponse.json(
          {
            error: {
              code: "invalid_template",
              message: "template.zpl: must contain a ^XA ... ^XZ label",
            },
          },
          { status: 422 },
        );
      }),
    );
    renderAuthenticatedAt("/templates/new");
    const user = userEvent.setup();

    await screen.findByRole("heading", { name: "New template", level: 1 });
    await user.click(screen.getByRole("button", { name: "Create template" }));
    expect(await screen.findByText("Enter a template ID.")).toBeInTheDocument();
    expect(postCalls).toBe(0);

    await user.type(screen.getByLabelText("Template ID"), "asset");
    fireEvent.change(screen.getByLabelText("ZPL source"), { target: { value: "not zpl" } });
    await user.click(screen.getByRole("button", { name: "Create template" }));

    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent(
        "template.zpl: must contain a ^XA ... ^XZ label",
      );
    });
    expect(postCalls).toBe(1);
    expect(screen.getByLabelText("Template ID")).toHaveValue("asset");
    expect(screen.getByLabelText("ZPL source")).toHaveValue("not zpl");
  });

  it("edits a template as a full replacement and navigates to the updated detail", async () => {
    let capturedBody: unknown;
    const updated: TemplateDetail = {
      id: "shipping",
      name: "Updated label",
      description: null,
      width_mm: 50.8,
      height_mm: 25.4,
      gap_mm: null,
      placeholders: [],
      zpl: "^XA^FDUpdated^FS^XZ",
    };
    server.use(
      authMeSuccess(),
      templateDetailSuccess(shippingTemplate),
      http.put(apiUrl("/api/v1/templates/shipping"), async ({ request }) => {
        capturedBody = await request.json();
        return HttpResponse.json(updated);
      }),
    );
    renderAuthenticatedAt("/templates/shipping/edit");
    const user = userEvent.setup();

    const nameInput = await screen.findByLabelText("Name");
    await waitFor(() => {
      expect(nameInput).toHaveValue("Shipping label");
    });
    expect(screen.getByLabelText("Template ID")).toHaveAttribute("readonly");
    await user.clear(nameInput);
    await user.type(nameInput, "Updated label");
    await user.clear(screen.getByLabelText("Description"));
    await user.clear(screen.getByLabelText("Width (mm)"));
    await user.type(screen.getByLabelText("Width (mm)"), "50.8");
    await user.clear(screen.getByLabelText("Height (mm)"));
    await user.type(screen.getByLabelText("Height (mm)"), "25.4");
    await user.clear(screen.getByLabelText("Gap (mm)"));
    fireEvent.change(screen.getByLabelText("ZPL source"), {
      target: { value: updated.zpl },
    });
    await user.click(screen.getByRole("button", { name: "Save template" }));

    expect(
      await screen.findByRole("heading", { name: "Updated label", level: 1 }),
    ).toBeInTheDocument();
    expect(window.location.pathname).toBe("/templates/shipping");
    expect(capturedBody).toEqual({
      name: "Updated label",
      description: null,
      width_mm: 50.8,
      height_mm: 25.4,
      gap_mm: null,
      zpl: "^XA^FDUpdated^FS^XZ",
    });
  });
});
