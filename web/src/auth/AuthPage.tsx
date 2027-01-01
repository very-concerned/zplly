import { zodResolver } from "@hookform/resolvers/zod";
import type { ReactElement } from "react";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";

import { ApiError } from "../api/errors";
import { useAuth } from "./authContext";

const authFormSchema = z.object({
  apiKey: z
    .string()
    .trim()
    .min(1, "Enter an API key.")
    .refine((value) => !/\s/.test(value), "API key must not contain whitespace."),
  remember: z.boolean(),
});

type AuthFormValues = z.infer<typeof authFormSchema>;

export function AuthPage(): ReactElement {
  const { signIn, startupError } = useAuth();
  const [showKey, setShowKey] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const {
    register,
    handleSubmit,
    formState: { errors, isSubmitting },
  } = useForm<AuthFormValues>({
    resolver: zodResolver(authFormSchema),
    defaultValues: { apiKey: "", remember: false },
  });

  const submit = handleSubmit(async (values): Promise<void> => {
    setSubmitError(null);
    try {
      await signIn(values.apiKey, values.remember);
    } catch (error) {
      setSubmitError(error instanceof ApiError ? error.message : "Unable to verify the API key.");
    }
  });

  const errorMessage = submitError ?? startupError;

  return (
    <main className="auth-page">
      <section className="auth-card" aria-labelledby="auth-title">
        <p className="eyebrow">zplly</p>
        <h1 id="auth-title">Connect to your print server</h1>
        <p className="muted">
          Enter an API key created on the server with <code>zplly apikey create</code>. The key is
          sent only to this server in an Authorization header.
        </p>
        <form
          className="auth-form"
          noValidate
          onSubmit={(event) => {
            void submit(event);
          }}
        >
          <div className="field">
            <label htmlFor="api-key">API key</label>
            <div className="secret-input">
              <input
                id="api-key"
                type={showKey ? "text" : "password"}
                autoComplete="off"
                spellCheck={false}
                placeholder="zplly_..."
                aria-invalid={errors.apiKey !== undefined}
                aria-describedby={errors.apiKey !== undefined ? "api-key-error" : "api-key-help"}
                {...register("apiKey")}
              />
              <button
                type="button"
                className="secondary-button"
                aria-pressed={showKey}
                onClick={() => {
                  setShowKey((visible) => !visible);
                }}
              >
                {showKey ? "Hide" : "Show"}
              </button>
            </div>
            <p id="api-key-help" className="hint">
              Use <code>admin</code> for template editing, or <code>read</code>/<code>print</code>{" "}
              for narrower access.
            </p>
            {errors.apiKey?.message !== undefined && (
              <p id="api-key-error" className="field-error" role="alert">
                {errors.apiKey.message}
              </p>
            )}
          </div>

          <label className="checkbox-row" htmlFor="remember-key">
            <input id="remember-key" type="checkbox" {...register("remember")} />
            <span>Remember key on this device</span>
          </label>
          <p className="hint warning">
            Off by default. If enabled, the key is stored in this browser&apos;s local storage and
            can be read by anyone with access to this browser profile. Avoid enabling it on shared
            computers, and use HTTPS whenever the server is reachable remotely.
          </p>

          {errorMessage !== null && (
            <p className="form-error" role="alert">
              {errorMessage}
            </p>
          )}

          <button type="submit" className="primary-button" disabled={isSubmitting}>
            {isSubmitting ? "Verifying key..." : "Connect"}
          </button>
        </form>
      </section>
    </main>
  );
}
