import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { UseMutationResult, UseQueryResult } from "@tanstack/react-query";

import { useAuth } from "../auth/authContext";
import type {
  TemplateCreateRequest,
  TemplateDetail,
  TemplateSummary,
  TemplateUpdateRequest,
} from "./generated/types.gen";

export const templateKeys = {
  all: ["templates"] as const,
  list: () => ["templates", "list"] as const,
  detail: (templateId: string) => ["templates", "detail", templateId] as const,
};

export function useTemplatesQuery(): UseQueryResult<TemplateSummary[]> {
  const { api } = useAuth();
  return useQuery({
    queryKey: templateKeys.list(),
    queryFn: () => api.listTemplates(),
  });
}

export function useTemplateQuery(templateId: string): UseQueryResult<TemplateDetail> {
  const { api } = useAuth();
  return useQuery({
    queryKey: templateKeys.detail(templateId),
    queryFn: () => api.getTemplate(templateId),
    enabled: templateId !== "",
  });
}

export function useCreateTemplateMutation(): UseMutationResult<
  TemplateDetail,
  Error,
  TemplateCreateRequest
> {
  const { api } = useAuth();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body) => api.createTemplate(body),
    onSuccess: (template) => {
      queryClient.setQueryData(templateKeys.detail(template.id), template);
      void queryClient.invalidateQueries({ queryKey: templateKeys.list() });
    },
  });
}

export function useUpdateTemplateMutation(
  templateId: string,
): UseMutationResult<TemplateDetail, Error, TemplateUpdateRequest> {
  const { api } = useAuth();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body) => api.updateTemplate(templateId, body),
    onSuccess: (template) => {
      queryClient.setQueryData(templateKeys.detail(template.id), template);
      void queryClient.invalidateQueries({ queryKey: templateKeys.list() });
    },
  });
}

export function useDeleteTemplateMutation(): UseMutationResult<void, Error, string> {
  const { api } = useAuth();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (templateId) => api.deleteTemplate(templateId),
    onSuccess: (_result, templateId) => {
      queryClient.removeQueries({ queryKey: templateKeys.detail(templateId) });
      void queryClient.invalidateQueries({ queryKey: templateKeys.list() });
    },
  });
}
