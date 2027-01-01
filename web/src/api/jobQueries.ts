import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { UseMutationResult, UseQueryResult } from "@tanstack/react-query";

import { useAuth } from "../auth/authContext";
import type { JobListQuery } from "./client";
import type { JobResponse } from "./generated/types.gen";

export const jobKeys = {
  all: ["jobs"] as const,
  lists: () => ["jobs", "list"] as const,
  list: (query: JobListQuery) => ["jobs", "list", query] as const,
  detail: (jobId: string) => ["jobs", "detail", jobId] as const,
};

function isActiveJob(job: JobResponse | undefined): boolean {
  return job?.status === "queued" || job?.status === "sending";
}

export function useJobsQuery(query: JobListQuery): UseQueryResult<JobResponse[]> {
  const { api } = useAuth();
  return useQuery({
    queryKey: jobKeys.list(query),
    queryFn: () => api.listJobs(query),
    refetchInterval: (currentQuery) =>
      currentQuery.state.data?.some((job) => isActiveJob(job)) === true ? 2000 : false,
  });
}

export function useJobQuery(jobId: string): UseQueryResult<JobResponse> {
  const { api } = useAuth();
  return useQuery({
    queryKey: jobKeys.detail(jobId),
    queryFn: () => api.getJob(jobId),
    enabled: jobId !== "",
    refetchInterval: (currentQuery) => (isActiveJob(currentQuery.state.data) ? 2000 : false),
  });
}

export function useCancelJobMutation(): UseMutationResult<JobResponse, Error, string> {
  const { api } = useAuth();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (jobId) => api.cancelJob(jobId),
    onSuccess: (job, jobId) => {
      queryClient.setQueryData(jobKeys.detail(jobId), job);
      void queryClient.invalidateQueries({ queryKey: jobKeys.lists() });
    },
  });
}
