import type {
  AiAttachmentMeta,
  AiChatRequest,
  AiChatResponse,
  AiConversationDetail,
  AiConversationSummary,
} from '@/types';
import { apiRequest } from './apiClient';

export interface AiStatusResponse {
  llmConfigured: boolean;
  llmVerified?: boolean | null;
  llmError?: string | null;
  llmProvider: string;
  llmModel?: string | null;
  sttConfigured: boolean;
  ttsConfigured: boolean;
  ttsVerified?: boolean;
  ttsError?: string | null;
  webSearchConfigured: boolean;
  embeddingConfigured?: boolean;
  embeddingMode?: string;
  fts5KeywordSearchAvailable?: boolean;
  visionSupported?: boolean;
  videoSupported?: boolean;
  ocrAvailable?: boolean;
  ocrEngine?: string;
  verifiedAt?: string | null;
}

export interface RagSyncJob {
  id: number;
  sourceType: 'knowledge_base' | 'document' | 'external' | string;
  sourceKey: string;
  sha256Hex: string;
  status: 'pending' | 'running' | 'completed' | 'failed';
  attempts: number;
  maxAttempts: number;
  nextAttemptAt: string | null;
  errorMessage: string | null;
  checkpoint: Record<string, unknown>;
  updatedAt: string;
}

export interface RagSyncStatusResponse {
  counts: {
    pending: number;
    running: number;
    completed: number;
    failed: number;
  };
  targetEmbeddingModel?: string;
  staleChunks?: number;
  totalChunks?: number;
  needsReindex?: boolean;
  jobs: RagSyncJob[];
}

export interface RagSyncTriggerResponse {
  enqueued: number;
  requeuedStale?: number;
  completed: number;
  failed: number;
}

export const aiService = {
  async getStatus(verify = true, refresh = false): Promise<AiStatusResponse> {
    const params = new URLSearchParams();
    if (verify) params.set('verify', '1');
    if (refresh) params.set('refresh', '1');
    const qs = params.toString();
    const { data } = await apiRequest<AiStatusResponse>(`/api/ai/status${qs ? `?${qs}` : ''}`, {
      timeoutMs: 12_000,
    });
    return data;
  },

  async listConversations(): Promise<AiConversationSummary[]> {
    const { data } = await apiRequest<AiConversationSummary[]>('/api/ai/conversations');
    return data;
  },

  async getConversation(conversationId: number): Promise<AiConversationDetail> {
    const { data } = await apiRequest<AiConversationDetail>(
      `/api/ai/conversations/${conversationId}`
    );
    return data;
  },

  async deleteConversation(conversationId: number) {
    const { data } = await apiRequest<{ deleted: boolean; conversationId: number }>(
      `/api/ai/conversations/${conversationId}`,
      { method: 'DELETE' }
    );
    return data;
  },

  async uploadDocument(
    file: File,
    conversationId?: number | null,
    signal?: AbortSignal
  ): Promise<AiAttachmentMeta> {
    const form = new FormData();
    form.append('file', file, file.name);
    if (conversationId) form.append('conversationId', String(conversationId));
    const { data } = await apiRequest<AiAttachmentMeta>('/api/ai/upload', {
      method: 'POST',
      formData: form,
      timeoutMs: 90_000,
      signal,
    });
    return data;
  },

  async sendChat(payload: AiChatRequest, signal?: AbortSignal): Promise<AiChatResponse> {
    const { data } = await apiRequest<AiChatResponse>('/api/ai/chat', {
      method: 'POST',
      body: payload,
      timeoutMs: 90_000,
      signal,
    });
    return data;
  },

  async transcribeAudio(audioBlob: Blob, filename = 'recording.webm'): Promise<string> {
    const form = new FormData();
    form.append('audio', audioBlob, filename);
    const { data } = await apiRequest<{ transcript: string }>('/api/ai/transcribe', {
      method: 'POST',
      formData: form,
    });
    return data.transcript;
  },

  async getRagSyncStatus(): Promise<RagSyncStatusResponse> {
    const { data } = await apiRequest<RagSyncStatusResponse>('/api/ai/rag/sync-status');
    return data;
  },

  async triggerRagSync(): Promise<RagSyncTriggerResponse> {
    const { data } = await apiRequest<RagSyncTriggerResponse>('/api/ai/rag/sync', {
      method: 'POST',
    });
    return data;
  },
};
