import { useMutation, useQueryClient } from "@tanstack/react-query";
import type { UseMutationResult } from "@tanstack/react-query";

import { useAuth } from "../auth/authContext";
import type { BatchPrintRequest, JobResponse, PrintRequest } from "./generated/types.gen";
import { jobKeys } from "./jobQueries";
import { printerKeys } from "./printerQueries";

export function useSubmitPrintMutation(): UseMutationResult<JobResponse, Error, PrintRequest> {
  const { api } = useAuth();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body) => api.submitPrint(body),
    onSuccess: (job) => {
      queryClient.setQueryData(jobKeys.detail(job.id), job);
      void queryClient.invalidateQueries({ queryKey: jobKeys.lists() });
      void queryClient.invalidateQueries({ queryKey: printerKeys.all });
    },
  });
}

export function useSubmitBatchMutation(): UseMutationResult<JobResponse, Error, BatchPrintRequest> {
  const { api } = useAuth();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body) => api.submitBatch(body),
    onSuccess: (job) => {
      queryClient.setQueryData(jobKeys.detail(job.id), job);
      void queryClient.invalidateQueries({ queryKey: jobKeys.lists() });
      void queryClient.invalidateQueries({ queryKey: printerKeys.all });
    },
  });
}
