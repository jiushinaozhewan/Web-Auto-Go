import { useEffect } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import apiClient from '@/lib/api-client';
import {
  readLegacyCustomActionDefinitions,
  removeLegacyCustomActionDefinitions,
} from '@/lib/custom-action-legacy';
import { queryKeys } from '@/lib/query-client';
import type {
  CustomAction,
  CustomActionExportEnvelope,
  CustomActionImportResponse,
  CustomActionListResponse,
} from '@/types';

export type CustomActionCreateRequest = Pick<
  CustomAction,
  'name' | 'type_key' | 'description' | 'actions' | 'enabled' | 'params_schema'
>;
export type CustomActionUpdateRequest = Partial<CustomActionCreateRequest>;

const LEGACY_MIGRATION_DESCRIPTION = '从旧版本地自定义动作自动迁移';
let legacyMigrationSignatureInFlight: string | null = null;

export function useCustomActions() {
  return useQuery({
    queryKey: queryKeys.customActions.all,
    queryFn: async () => {
      const response = await apiClient.get<CustomActionListResponse>('/custom-actions/');
      return response.data;
    },
  });
}

export function useMigrateLegacyCustomActions(customActions: CustomAction[] | undefined) {
  const queryClient = useQueryClient();

  useEffect(() => {
    if (!customActions) return;

    const legacyDefinitions = readLegacyCustomActionDefinitions();
    if (legacyDefinitions.length === 0) return;

    const existingKeys = new Set(customActions.map((item) => item.type_key));
    const migratedNames = new Set(
      customActions
        .filter((item) => item.description === LEGACY_MIGRATION_DESCRIPTION)
        .map((item) => item.name),
    );
    const alreadySettledIds = legacyDefinitions
      .filter((item) => existingKeys.has(item.id) || migratedNames.has(item.label))
      .map((item) => item.id);
    if (alreadySettledIds.length > 0) {
      removeLegacyCustomActionDefinitions(alreadySettledIds);
    }

    const pending = legacyDefinitions.filter(
      (item) => item.id && !alreadySettledIds.includes(item.id),
    );
    if (pending.length === 0) return;

    const signature = pending
      .map((item) => `${item.id}:${item.label}:${item.actions.length}`)
      .join('|');
    if (legacyMigrationSignatureInFlight === signature) return;
    legacyMigrationSignatureInFlight = signature;

    void Promise.allSettled(
      pending.map(async (item) => {
        await apiClient.post<CustomAction>('/custom-actions/', {
          name: item.label,
          type_key: item.id,
          description: LEGACY_MIGRATION_DESCRIPTION,
          source: 'legacy_migration',
          enabled: true,
          actions: item.actions,
        });
        return item.id;
      }),
    )
      .then((results) => {
        const migratedIds = results
          .filter(
            (result): result is PromiseFulfilledResult<string> => result.status === 'fulfilled',
          )
          .map((result) => result.value);
        if (migratedIds.length > 0) {
          removeLegacyCustomActionDefinitions(migratedIds);
          queryClient.invalidateQueries({ queryKey: queryKeys.customActions.all });
        }
        results
          .filter((result): result is PromiseRejectedResult => result.status === 'rejected')
          .forEach((result) => {
            console.error('旧版自定义动作迁移失败', result.reason);
          });
      })
      .finally(() => {
        if (legacyMigrationSignatureInFlight === signature) {
          legacyMigrationSignatureInFlight = null;
        }
      });
  }, [customActions, queryClient]);
}

export function useCreateCustomAction() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: async (payload: CustomActionCreateRequest) => {
      const response = await apiClient.post<CustomAction>('/custom-actions/', payload);
      return response.data;
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.customActions.all });
    },
  });
}

export function useUpdateCustomAction() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: async ({ id, data }: { id: number; data: CustomActionUpdateRequest }) => {
      const response = await apiClient.put<CustomAction>(`/custom-actions/${id}`, data);
      return response.data;
    },
    onSuccess: (_, variables) => {
      queryClient.invalidateQueries({ queryKey: queryKeys.customActions.all });
      queryClient.invalidateQueries({ queryKey: queryKeys.customActions.detail(variables.id) });
    },
  });
}

export function useDeleteCustomAction() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: async (id: number) => {
      await apiClient.delete(`/custom-actions/${id}`);
      return id;
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.customActions.all });
    },
  });
}

export function useExportCustomAction() {
  return useMutation({
    mutationFn: async (id: number) => {
      const response = await apiClient.get<CustomActionExportEnvelope>(
        `/custom-actions/${id}/export`,
      );
      return response.data;
    },
  });
}

export function useImportCustomAction() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: async (envelope: CustomActionExportEnvelope) => {
      const response = await apiClient.post<CustomActionImportResponse>(
        '/custom-actions/import',
        envelope,
      );
      return response.data;
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.customActions.all });
    },
  });
}
