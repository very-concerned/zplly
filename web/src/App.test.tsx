import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it } from "vitest";

import { App } from "./App";
import { apiUrl, authMeSuccess, authMeUnauthorized, server, testIdentity } from "./test/server";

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

describe("authentication gate", () => {
  it("shows the auth page when no key is stored", async () => {
    render(<App />);

    expect(
      await screen.findByRole("heading", { name: "Connect to your print server" }),
    ).toBeInTheDocument();
    expect(screen.getByLabelText("API key")).toHaveAttribute("type", "password");
    expect(screen.getByRole("button", { name: "Connect" })).toBeEnabled();
  });

  it("verifies a key in memory by default and enters the app shell", async () => {
    const authorizationHeaders: (string | null)[] = [];
    server.use(
      http.get(apiUrl("/api/v1/auth/me"), ({ request }) => {
        authorizationHeaders.push(request.headers.get("authorization"));
        return HttpResponse.json(testIdentity);
      }),
    );
    const user = userEvent.setup();
    render(<App />);

    await screen.findByRole("heading", { name: "Connect to your print server" });
    await user.type(screen.getByLabelText("API key"), "zplly_session_key");
    await user.click(screen.getByRole("button", { name: "Connect" }));

    expect(await screen.findByRole("heading", { name: "Templates", level: 1 })).toBeInTheDocument();
    expect(screen.getByText("admin", { selector: ".key-name" })).toBeInTheDocument();
    expect(screen.getByText("admin", { selector: ".scope-badge" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Printers" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Templates" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Jobs" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Print" })).toBeInTheDocument();
    expect(authorizationHeaders).toEqual(["Bearer zplly_session_key"]);
    expect(window.localStorage.getItem(STORAGE_KEY)).toBeNull();
  });

  it("stores a key only with explicit remember opt-in and clears it on forget", async () => {
    server.use(authMeSuccess());
    const user = userEvent.setup();
    render(<App />);

    await screen.findByRole("heading", { name: "Connect to your print server" });
    await user.type(screen.getByLabelText("API key"), "zplly_remembered_key");
    await user.click(screen.getByRole("checkbox", { name: "Remember key on this device" }));
    await user.click(screen.getByRole("button", { name: "Connect" }));

    await screen.findByRole("heading", { name: "Templates", level: 1 });
    expect(window.localStorage.getItem(STORAGE_KEY)).toBe("zplly_remembered_key");

    await user.click(screen.getByRole("button", { name: "Forget key" }));
    expect(
      await screen.findByRole("heading", { name: "Connect to your print server" }),
    ).toBeInTheDocument();
    expect(window.localStorage.getItem(STORAGE_KEY)).toBeNull();
  });

  it("verifies a remembered key on startup", async () => {
    window.localStorage.setItem(STORAGE_KEY, "zplly_saved_key");
    const authorizationHeaders: (string | null)[] = [];
    server.use(
      http.get(apiUrl("/api/v1/auth/me"), ({ request }) => {
        authorizationHeaders.push(request.headers.get("authorization"));
        return HttpResponse.json(testIdentity);
      }),
    );

    render(<App />);

    expect(await screen.findByRole("status")).toHaveTextContent("Checking saved API key");
    expect(await screen.findByRole("heading", { name: "Templates", level: 1 })).toBeInTheDocument();
    expect(authorizationHeaders).toEqual(["Bearer zplly_saved_key"]);
    expect(window.localStorage.getItem(STORAGE_KEY)).toBe("zplly_saved_key");
  });

  it("clears a rejected remembered key and shows the auth page", async () => {
    window.localStorage.setItem(STORAGE_KEY, "zplly_stale_key");
    server.use(authMeUnauthorized());

    render(<App />);

    expect(
      await screen.findByRole("heading", { name: "Connect to your print server" }),
    ).toBeInTheDocument();
    expect(window.localStorage.getItem(STORAGE_KEY)).toBeNull();
    expect(screen.getByRole("alert")).toHaveTextContent("Your API key was rejected");
  });

  it("shows an error for a rejected key entered in the form", async () => {
    server.use(authMeUnauthorized());
    const user = userEvent.setup();
    render(<App />);

    await screen.findByRole("heading", { name: "Connect to your print server" });
    await user.type(screen.getByLabelText("API key"), "zplly_bad_key");
    await user.click(screen.getByRole("button", { name: "Connect" }));

    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent("missing or invalid API key");
    });
    expect(
      screen.getByRole("heading", { name: "Connect to your print server" }),
    ).toBeInTheDocument();
    expect(window.localStorage.getItem(STORAGE_KEY)).toBeNull();
  });

  it("validates the key field locally before making a request", async () => {
    const requests: string[] = [];
    server.use(
      http.get(apiUrl("/api/v1/auth/me"), ({ request }) => {
        requests.push(request.url);
        return HttpResponse.json(testIdentity);
      }),
    );
    const user = userEvent.setup();
    render(<App />);

    await screen.findByRole("heading", { name: "Connect to your print server" });
    await user.click(screen.getByRole("button", { name: "Connect" }));
    expect(await screen.findByText("Enter an API key.")).toBeInTheDocument();
    expect(requests).toEqual([]);
  });
});
