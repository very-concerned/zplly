import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { UseMutationResult, UseQueryResult } from "@tanstack/react-query";

import { useAuth } from "../auth/authContext";
import type { CalibrationResponse, JobResponse, PrinterResponse } from "./generated/types.gen";
import { jobKeys } from "./jobQueries";

export const printerKeys = {
  all: ["printers"] as const,
  list: () => ["printers", "list"] as const,
};

export function usePrintersQuery(): UseQueryResult<PrinterResponse[]> {
  const { api } = useAuth();
  return useQuery({
    queryKey: printerKeys.list(),
    queryFn: () => api.listPrinters(),
    refetchInterval: 3000,
  });
}

export function useCalibratePrinterMutation(): UseMutationResult<
  CalibrationResponse,
  Error,
  string
> {
  const { api } = useAuth();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (printerId) => api.calibratePrinter(printerId),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: printerKeys.all });
    },
  });
}

export function useTestPrintMutation(): UseMutationResult<JobResponse, Error, string> {
  const { api } = useAuth();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (printerId) => api.testPrint(printerId),
    onSuccess: (job) => {
      queryClient.setQueryData(jobKeys.detail(job.id), job);
      void queryClient.invalidateQueries({ queryKey: printerKeys.all });
      void queryClient.invalidateQueries({ queryKey: jobKeys.lists() });
    },
  });
}
