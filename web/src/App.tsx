import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactElement } from "react";
import { useState } from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router";

import { AuthPage } from "./auth/AuthPage";
import { AuthProvider } from "./auth/AuthProvider";
import { useAuth } from "./auth/authContext";
import { AppShell } from "./components/AppShell";
import { RequireAdmin } from "./components/RequireAdmin";
import { JobDetailPage } from "./pages/JobDetailPage";
import { JobsPage } from "./pages/JobsPage";
import { PrintPage } from "./pages/PrintPage";
import { PrintersPage } from "./pages/PrintersPage";
import { TemplateDetailPage } from "./pages/TemplateDetailPage";
import { TemplateEditorPage } from "./pages/TemplateEditorPage";
import { TemplatesPage } from "./pages/TemplatesPage";

function AppRoutes(): ReactElement {
  const { status } = useAuth();

  if (status === "checking") {
    return (
      <main className="auth-page">
        <p className="loading-message" role="status">
          Checking saved API key...
        </p>
      </main>
    );
  }

  const authenticated = status === "authenticated";

  return (
    <Routes>
      <Route
        path="/auth"
        element={authenticated ? <Navigate to="/templates" replace /> : <AuthPage />}
      />
      <Route element={authenticated ? <AppShell /> : <Navigate to="/auth" replace />}>
        <Route index element={<Navigate to="/templates" replace />} />
        <Route path="templates" element={<TemplatesPage />} />
        <Route
          path="templates/new"
          element={
            <RequireAdmin>
              <TemplateEditorPage />
            </RequireAdmin>
          }
        />
        <Route path="templates/:templateId" element={<TemplateDetailPage />} />
        <Route
          path="templates/:templateId/edit"
          element={
            <RequireAdmin>
              <TemplateEditorPage />
            </RequireAdmin>
          }
        />
        <Route path="printers" element={<PrintersPage />} />
        <Route path="jobs" element={<JobsPage />} />
        <Route path="jobs/:jobId" element={<JobDetailPage />} />
        <Route path="print" element={<PrintPage />} />
      </Route>
      <Route path="*" element={<Navigate to={authenticated ? "/templates" : "/auth"} replace />} />
    </Routes>
  );
}

export function App(): ReactElement {
  const [queryClient] = useState<QueryClient>(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            retry: 1,
            refetchOnWindowFocus: false,
          },
        },
      }),
  );

  return (
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <AuthProvider>
          <AppRoutes />
        </AuthProvider>
      </BrowserRouter>
    </QueryClientProvider>
  );
}
