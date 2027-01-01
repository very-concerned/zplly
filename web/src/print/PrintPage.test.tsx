import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it } from "vitest";

import { App } from "../App";
import type { JobResponse } from "../api/generated/types.gen";
import {
  apiUrl,
  authMeSuccess,
  printersListSuccess,
  queuedJob,
  server,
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

function renderPrintPage(): void {
  window.localStorage.setItem(STORAGE_KEY, "zplly_test_key");
  window.history.replaceState({}, "", "/print");
  render(<App />);
}

describe("print forms", () => {
  it("submits a single label with dynamic placeholder fields and cutter-aware cut option", async () => {
    let capturedBody: unknown;
    const submitted: JobResponse = {
      ...queuedJob,
      id: "job-single",
      reference: "order-99",
      blocked_reason: null,
    };
    server.use(
      authMeSuccess(testIdentity),
      printersListSuccess(),
      templatesListSuccess(),
      http.post(apiUrl("/api/v1/print"), async ({ request }) => {
        capturedBody = await request.json();
        return HttpResponse.json(submitted, { status: 202 });
      }),
    );
    renderPrintPage();
    const user = userEvent.setup();

    expect(await screen.findByRole("heading", { name: "Print", level: 1 })).toBeInTheDocument();
    await screen.findByLabelText("Printer");
    expect(screen.queryByLabelText("Cut after label")).not.toBeInTheDocument();

    await user.selectOptions(screen.getByLabelText("Printer"), "warehouse");
    expect(screen.queryByLabelText("Cut after label")).not.toBeInTheDocument();
    expect(screen.getByText(/Cutting is not available/)).toBeInTheDocument();

    await user.selectOptions(screen.getByLabelText("Printer"), "shipping");
    expect(screen.getByLabelText("Cut after label")).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText("Template"), "shipping");
    await user.type(screen.getByLabelText("order_id"), "ORD-1");
    await user.type(screen.getByLabelText("customer_name"), "Ada");
    await user.type(screen.getByLabelText("Reference (optional)"), "order-99");
    await user.click(screen.getByLabelText("Cut after label"));
    await user.click(screen.getByRole("button", { name: "Print label" }));

    expect(await screen.findByRole("heading", { name: "Job submitted" })).toBeInTheDocument();
    expect(screen.getByText("job-single")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "View job details" })).toHaveAttribute(
      "href",
      "/jobs/job-single",
    );
    expect(capturedBody).toEqual({
      printer: "shipping",
      template: "shipping",
      data: { order_id: "ORD-1", customer_name: "Ada" },
      cut: true,
      reference: "order-99",
    });
  });

  it("validates required fields locally and surfaces server errors without clearing inputs", async () => {
    let postCalls = 0;
    server.use(
      authMeSuccess(testIdentity),
      printersListSuccess(),
      templatesListSuccess(),
      http.post(apiUrl("/api/v1/print"), () => {
        postCalls += 1;
        return HttpResponse.json(
          {
            error: {
              code: "missing_value",
              message: "missing value for placeholder '${order_id}'",
            },
          },
          { status: 422 },
        );
      }),
    );
    renderPrintPage();
    const user = userEvent.setup();

    await screen.findByRole("heading", { name: "Print", level: 1 });
    await screen.findByLabelText("Printer");
    await user.click(screen.getByRole("button", { name: "Print label" }));
    expect(await screen.findByText("Select a printer.")).toBeInTheDocument();
    expect(screen.getByText("Select a template.")).toBeInTheDocument();
    expect(postCalls).toBe(0);

    await user.selectOptions(screen.getByLabelText("Printer"), "shipping");
    await user.selectOptions(screen.getByLabelText("Template"), "shipping");
    await user.click(screen.getByRole("button", { name: "Print label" }));
    expect(await screen.findAllByText("Required.")).toHaveLength(2);
    expect(postCalls).toBe(0);

    await user.type(screen.getByLabelText("order_id"), "ORD-1");
    await user.type(screen.getByLabelText("customer_name"), "Ada");
    await user.click(screen.getByRole("button", { name: "Print label" }));
    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent(
        "missing value for placeholder '${order_id}'",
      );
    });
    expect(postCalls).toBe(1);
    expect(screen.getByLabelText("order_id")).toHaveValue("ORD-1");
    expect(screen.getByLabelText("customer_name")).toHaveValue("Ada");
  });

  it("submits a batch with added, reordered, and removed items", async () => {
    let capturedBody: unknown;
    const submitted: JobResponse = {
      ...queuedJob,
      id: "job-batch",
      template: "__batch__",
      reference: "batch-1",
      kind: "batch",
      item_count: 2,
      blocked_reason: null,
    };
    server.use(
      authMeSuccess(testIdentity),
      printersListSuccess(),
      templatesListSuccess(),
      http.post(apiUrl("/api/v1/print/batch"), async ({ request }) => {
        capturedBody = await request.json();
        return HttpResponse.json(submitted, { status: 202 });
      }),
    );
    renderPrintPage();
    const user = userEvent.setup();

    await screen.findByRole("heading", { name: "Print", level: 1 });
    await user.click(await screen.findByRole("tab", { name: "Batch" }));
    await user.selectOptions(await screen.findByLabelText("Printer"), "shipping");
    expect(screen.getByLabelText("Cut once after final label")).toBeInTheDocument();

    const firstItem = screen.getByRole("group", { name: "Item 1" });
    await user.selectOptions(within(firstItem).getByLabelText("Template"), "shipping");
    await user.type(within(firstItem).getByLabelText("order_id"), "ORD-1");
    await user.type(within(firstItem).getByLabelText("customer_name"), "Ada");

    await user.click(screen.getByRole("button", { name: "Add item" }));
    const secondItem = screen.getByRole("group", { name: "Item 2" });
    await user.selectOptions(within(secondItem).getByLabelText("Template"), "returns");
    expect(within(secondItem).getByText("This template has no placeholders.")).toBeInTheDocument();

    await user.click(within(secondItem).getByRole("button", { name: "Move up" }));
    expect(
      within(screen.getByRole("group", { name: "Item 1" })).getByLabelText("Template"),
    ).toHaveValue("returns");
    await user.click(
      within(screen.getByRole("group", { name: "Item 1" })).getByRole("button", {
        name: "Move down",
      }),
    );
    expect(
      within(screen.getByRole("group", { name: "Item 2" })).getByLabelText("Template"),
    ).toHaveValue("returns");

    await user.click(screen.getByRole("button", { name: "Add item" }));
    const thirdItem = screen.getByRole("group", { name: "Item 3" });
    await user.click(within(thirdItem).getByRole("button", { name: "Remove" }));
    expect(screen.queryByRole("group", { name: "Item 3" })).not.toBeInTheDocument();

    await user.type(screen.getByLabelText("Reference (optional)"), "batch-1");
    await user.click(screen.getByLabelText("Cut once after final label"));
    await user.click(screen.getByRole("button", { name: "Print batch" }));

    expect(await screen.findByRole("heading", { name: "Job submitted" })).toBeInTheDocument();
    expect(screen.getByText("job-batch")).toBeInTheDocument();
    expect(capturedBody).toEqual({
      printer: "shipping",
      reference: "batch-1",
      cut: true,
      items: [
        {
          template: "shipping",
          data: { order_id: "ORD-1", customer_name: "Ada" },
        },
        { template: "returns", data: {} },
      ],
    });
  });
});
