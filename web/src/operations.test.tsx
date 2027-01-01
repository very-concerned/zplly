import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it } from "vitest";

import { App } from "./App";
import {
  apiUrl,
  authMeSuccess,
  cancelledJob,
  completedJob,
  failedJob,
  jobDetailSuccess,
  jobsListSuccess,
  printersListSuccess,
  queuedJob,
  server,
  testIdentity,
} from "./test/server";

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

describe("printer management", () => {
  it("shows printer status, media profile, errors, and admin actions", async () => {
    server.use(authMeSuccess(testIdentity), printersListSuccess());
    renderAuthenticatedAt("/printers");

    expect(await screen.findByRole("heading", { name: "Printers", level: 1 })).toBeInTheDocument();
    const onlineCard = await screen.findByRole("article", { name: "Shipping printer" });
    expect(within(onlineCard).getByText("online")).toBeInTheDocument();
    expect(within(onlineCard).getByText("/dev/usb/lp0")).toBeInTheDocument();
    expect(within(onlineCard).getByText("50.8 × 25.4 mm")).toBeInTheDocument();
    expect(within(onlineCard).getByText("3 mm")).toBeInTheDocument();
    expect(within(onlineCard).getByText("Enabled")).toBeInTheDocument();
    expect(within(onlineCard).getByRole("button", { name: "Calibrate" })).toBeInTheDocument();
    expect(within(onlineCard).getByRole("button", { name: "Test print" })).toBeInTheDocument();

    const offlineCard = screen.getByRole("article", { name: "Warehouse printer" });
    expect(within(offlineCard).getByText("offline")).toBeInTheDocument();
    expect(within(offlineCard).getByText("device_not_found")).toBeInTheDocument();
    expect(within(offlineCard).getByText("no matching USB printer found")).toBeInTheDocument();
    expect(within(offlineCard).getByText("No media profile configured.")).toBeInTheDocument();
  });

  it("hides maintenance actions for read-only keys", async () => {
    server.use(authMeSuccess({ name: "reader", scopes: ["read"] }), printersListSuccess());
    renderAuthenticatedAt("/printers");

    const card = await screen.findByRole("article", { name: "Shipping printer" });
    expect(within(card).queryByRole("button", { name: "Calibrate" })).not.toBeInTheDocument();
    expect(within(card).queryByRole("button", { name: "Test print" })).not.toBeInTheDocument();
  });

  it("confirms calibration and surfaces the server result", async () => {
    let calibratedPath = "";
    server.use(
      authMeSuccess(testIdentity),
      printersListSuccess(),
      http.post(apiUrl("/api/v1/printers/shipping/calibrate"), ({ request }) => {
        calibratedPath = new URL(request.url).pathname;
        return HttpResponse.json({
          printer: "shipping",
          bytes_written: 29,
          message: "media calibration sent; the printer feeds 1-4 labels before it is ready",
        });
      }),
    );
    renderAuthenticatedAt("/printers");
    const user = userEvent.setup();

    const card = await screen.findByRole("article", { name: "Shipping printer" });
    await user.click(within(card).getByRole("button", { name: "Calibrate" }));
    const dialog = await screen.findByRole("dialog", { name: "Calibrate media?" });
    expect(within(dialog).getByText(/feeds 1-4 labels/)).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(calibratedPath).toBe("");

    await user.click(within(card).getByRole("button", { name: "Calibrate" }));
    const nextDialog = await screen.findByRole("dialog", { name: "Calibrate media?" });
    await user.click(within(nextDialog).getByRole("button", { name: "Calibrate" }));
    expect(
      await within(card).findByText(/media calibration sent.*29 bytes written/),
    ).toBeInTheDocument();
    expect(calibratedPath).toBe("/api/v1/printers/shipping/calibrate");
  });

  it("confirms test print, links the queued job, and shows action errors", async () => {
    let testPrintPath = "";
    server.use(
      authMeSuccess(testIdentity),
      printersListSuccess(),
      http.post(apiUrl("/api/v1/printers/shipping/test-print"), ({ request }) => {
        testPrintPath = new URL(request.url).pathname;
        return HttpResponse.json(
          { ...queuedJob, id: "job-test", template: "__test_print__" },
          { status: 202 },
        );
      }),
    );
    renderAuthenticatedAt("/printers");
    const user = userEvent.setup();

    const card = await screen.findByRole("article", { name: "Shipping printer" });
    await user.click(within(card).getByRole("button", { name: "Test print" }));
    const dialog = await screen.findByRole("dialog", { name: "Print test label?" });
    await user.click(within(dialog).getByRole("button", { name: "Test print" }));
    expect(
      await within(card).findByText("Test print job job-test accepted (queued)."),
    ).toBeInTheDocument();
    expect(within(card).getByRole("link", { name: "View job" })).toHaveAttribute(
      "href",
      "/jobs/job-test",
    );
    expect(testPrintPath).toBe("/api/v1/printers/shipping/test-print");

    server.use(
      http.post(apiUrl("/api/v1/printers/shipping/test-print"), () =>
        HttpResponse.json(
          {
            error: {
              code: "printer_unavailable",
              message: "printer 'shipping' is unavailable: no matching USB printer found",
            },
          },
          { status: 503 },
        ),
      ),
    );
    await user.click(within(card).getByRole("button", { name: "Test print" }));
    const errorDialog = await screen.findByRole("dialog", { name: "Print test label?" });
    await user.click(within(errorDialog).getByRole("button", { name: "Test print" }));
    await waitFor(() => {
      expect(within(errorDialog).getByRole("alert")).toHaveTextContent(
        "printer 'shipping' is unavailable",
      );
    });
  });
});

describe("job management", () => {
  it("lists jobs, shows active/blocked state, and updates URL filters", async () => {
    const requestedUrls: string[] = [];
    server.use(
      authMeSuccess(testIdentity),
      printersListSuccess(),
      http.get(apiUrl("/api/v1/jobs"), ({ request }) => {
        requestedUrls.push(request.url);
        return HttpResponse.json([queuedJob, completedJob]);
      }),
    );
    renderAuthenticatedAt("/jobs");
    const user = userEvent.setup();

    expect(await screen.findByRole("heading", { name: "Jobs", level: 1 })).toBeInTheDocument();
    const queuedRow = await screen.findByRole("row", { name: /job-queued/ });
    expect(within(queuedRow).getByText("queued")).toBeInTheDocument();
    expect(within(queuedRow).getByText("printer offline")).toBeInTheDocument();
    expect(within(queuedRow).getAllByText("shipping")).toHaveLength(2);
    expect(within(queuedRow).getByText("order-1")).toBeInTheDocument();
    expect(within(queuedRow).getByRole("button", { name: "Cancel" })).toBeInTheDocument();

    const completedRow = screen.getByRole("row", { name: /job-completed/ });
    expect(within(completedRow).getByText("completed")).toBeInTheDocument();
    expect(within(completedRow).getByText(/2 items/)).toBeInTheDocument();
    expect(within(completedRow).queryByRole("button", { name: "Cancel" })).not.toBeInTheDocument();

    await user.selectOptions(screen.getByLabelText("Printer"), "warehouse");
    await waitFor(() => {
      expect(window.location.search).toContain("printer=warehouse");
    });
    await user.selectOptions(screen.getByLabelText("Status"), "queued");
    await waitFor(() => {
      expect(window.location.search).toContain("status=queued");
    });
    await waitFor(() => {
      expect(requestedUrls.some((url) => url.includes("printer=warehouse"))).toBe(true);
      expect(requestedUrls.some((url) => url.includes("status=queued"))).toBe(true);
    });
  });

  it("hides cancel controls for read-only keys", async () => {
    server.use(
      authMeSuccess({ name: "reader", scopes: ["read"] }),
      printersListSuccess(),
      jobsListSuccess(),
    );
    renderAuthenticatedAt("/jobs");

    await screen.findByRole("row", { name: /job-queued/ });
    expect(screen.queryByRole("button", { name: "Cancel" })).not.toBeInTheDocument();
  });

  it("shows job detail details, blocked state, and cancels queued jobs", async () => {
    let cancelledPath = "";
    server.use(
      authMeSuccess({ name: "printer", scopes: ["print"] }),
      jobDetailSuccess(queuedJob),
      http.delete(apiUrl("/api/v1/jobs/job-queued"), ({ request }) => {
        cancelledPath = new URL(request.url).pathname;
        return HttpResponse.json(cancelledJob);
      }),
    );
    renderAuthenticatedAt("/jobs/job-queued");
    const user = userEvent.setup();

    expect(
      await screen.findByRole("heading", { name: "Job details", level: 1 }),
    ).toBeInTheDocument();
    expect(screen.getByText("job-queued")).toBeInTheDocument();
    expect(screen.getByText(/This job is waiting/)).toHaveTextContent("printer offline");
    expect(screen.getByText("100 bytes total")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Cancel job" }));
    const dialog = await screen.findByRole("dialog", { name: "Cancel queued job?" });
    await user.click(within(dialog).getByRole("button", { name: "Cancel job" }));
    await waitFor(() => {
      expect(cancelledPath).toBe("/api/v1/jobs/job-queued");
    });
    expect(await screen.findByText("cancelled")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Cancel job" })).not.toBeInTheDocument();
  });

  it("shows terminal job errors without cancel controls", async () => {
    server.use(authMeSuccess({ name: "reader", scopes: ["read"] }), jobDetailSuccess(failedJob));
    renderAuthenticatedAt("/jobs/job-failed");

    expect(
      await screen.findByRole("heading", { name: "Job details", level: 1 }),
    ).toBeInTheDocument();
    expect(screen.getByText("invalid_write_count")).toBeInTheDocument();
    expect(screen.getByText("backend reported 0 of 200 bytes written")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Cancel job" })).not.toBeInTheDocument();
  });
});
