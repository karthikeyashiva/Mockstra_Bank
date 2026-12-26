/** AI Assistant conversations, multimodal attachments, RAG references, and audio types. */

import type { IsoTimestamp } from './common';

export type AiRole = 'user' | 'assistant' | 'system';

export interface AiAttachmentMeta {
  documentId: number;
  filename: string;
  mimeType: string;
  byteSize: number;
  docKind: 'pdf' | 'image' | 'text' | 'knowledge_base' | 'video';
  ingestionStatus: 'pending' | 'processed' | 'failed';
  contentUrl?: string | null;
}

export interface AiSourceReference {
  documentId: number | null;
  filename: string;
  pageNumber: number | null;
  excerpt: string;
  sourceType: 'rag_document' | 'web_search' | 'live_account_record';
  url?: string | null;
  publishedDate?: string | null;
}

export interface AiMessage {
  id: number;
  conversationId: number;
  role: AiRole;
  contentText: string;
  attachments: AiAttachmentMeta[];
  sourceReferences: AiSourceReference[];
  audioUrl: string | null;
  audioDurationSec: number | null;
  modelProvider: string | null;
  modelName: string | null;
  createdAt: IsoTimestamp;
}

export interface AiConversationSummary {
  id: number;
  title: string;
  updatedAt: IsoTimestamp;
  createdAt: IsoTimestamp;
}

export interface AiConversationDetail extends AiConversationSummary {
  messages: AiMessage[];
}

export interface AiChatRequest {
  conversationId?: number | null;
  message: string;
  attachmentDocumentIds?: number[];
  requestAudioResponse?: boolean;
  useWebSearch?: boolean;
}

export interface AiChatResponse {
  conversationId: number;
  userMessage: AiMessage;
  assistantMessage: AiMessage;
  providerStatus: 'configured' | 'unconfigured_rag_only';
  ttsWarning?: string | null;
}
