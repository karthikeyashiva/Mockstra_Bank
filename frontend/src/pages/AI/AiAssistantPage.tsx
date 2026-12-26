import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react';
import {
  Bot,
  FileText,
  Film,
  Globe,
  Image as ImageIcon,
  MessageSquarePlus,
  Mic,
  MicOff,
  RefreshCw,
  Send,
  ShieldCheck,
  Trash2,
  Volume2,
  X,
  XCircle,
} from 'lucide-react';
import {
  AlertBanner,
  Badge,
  Button,
  ModuleIconBadge,
  WatermarkCard,
} from '@/components';
import { useToast } from '@/context/ToastContext';
import { useVoiceIO } from '@/hooks/useVoiceIO';
import { BankingLayout } from '@/layouts/BankingLayout';
import {
  aiService,
  type AiStatusResponse,
  type RagSyncStatusResponse,
} from '@/services/aiService';
import { ApiRequestError, resolveApiUrl } from '@/services/apiClient';
import type { AiAttachmentMeta, AiConversationDetail, AiConversationSummary } from '@/types';
import { DEFAULT_MAX_UPLOAD_BYTES } from '@/styles/theme';
import {
  formatBytes,
  validateImageFile,
  validatePdfFile,
  validateTextDocFile,
  type FileValidationResult,
} from '@/utils/files';

const ALLOWED_VIDEO_MIME_TYPES = ['video/mp4', 'video/webm', 'video/quicktime'] as const;

function validateVideoFile(
  file: File,
  maxBytes = DEFAULT_MAX_UPLOAD_BYTES
): FileValidationResult {
  const mime = file.type.toLowerCase();
  const extOk = /\.(mp4|webm|mov)$/i.test(file.name);
  if (
    (!ALLOWED_VIDEO_MIME_TYPES.includes(mime as (typeof ALLOWED_VIDEO_MIME_TYPES)[number]) &&
      mime !== '') ||
    !extOk
  ) {
    return {
      valid: false,
      error: 'Only MP4, WebM, and MOV video files are supported.',
    };
  }
  if (file.size <= 0) {
    return { valid: false, error: 'Selected video file is empty.' };
  }
  if (file.size > maxBytes) {
    return {
      valid: false,
      error: `Video exceeds the maximum allowed size of ${formatBytes(maxBytes)}.`,
    };
  }
  return { valid: true };
}

function resolveAttachmentMediaUrl(att: AiAttachmentMeta): string | null {
  if (att.docKind !== 'image' && att.docKind !== 'video') {
    return null;
  }
  return resolveApiUrl(att.contentUrl || `/api/ai/documents/${att.documentId}/content`);
}

const SUGGESTED_STARTER_TOPICS = [
  'Summarize my recent banking activity',
  'How does Mockstra Card reactivation work?',
  'Explain Mockstra cash denomination rules',
  'Check ATM transaction limits and safety',
];

function parseSafeWebSourceUrl(rawUrl?: string | null): { href: string; domain: string } | null {
  if (!rawUrl) return null;
  const trimmed = rawUrl.trim();
  if (!trimmed) return null;
  try {
    const parsed = new URL(trimmed);
    if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') {
      return null;
    }
    if (!parsed.hostname) return null;
    return { href: parsed.href, domain: parsed.hostname };
  } catch {
    return null;
  }
}

/** Screen 18: Multimodal AI Assistant powered by SQLite FTS5 RAG, configured LLM, & Voice I/O. */
export function AiAssistantPage() {
  const { pushToast } = useToast();
  const imageInputRef = useRef<HTMLInputElement | null>(null);
  const videoInputRef = useRef<HTMLInputElement | null>(null);
  const pdfInputRef = useRef<HTMLInputElement | null>(null);
  const textInputRef = useRef<HTMLInputElement | null>(null);
  const chatAbortRef = useRef<AbortController | null>(null);
  const uploadAbortRef = useRef<AbortController | null>(null);

  const [status, setStatus] = useState<AiStatusResponse | null>(null);
  const [ragSyncStatus, setRagSyncStatus] = useState<RagSyncStatusResponse | null>(null);
  const [conversations, setConversations] = useState<AiConversationSummary[]>([]);
  const [activeConversation, setActiveConversation] = useState<AiConversationDetail | null>(null);
  const [pendingAttachments, setPendingAttachments] = useState<AiAttachmentMeta[]>([]);

  const [promptInput, setPromptInput] = useState('');
  const [requestAudioResponse, setRequestAudioResponse] = useState(false);
  const [useWebSearch, setUseWebSearch] = useState(false);
  const [thinking, setThinking] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [syncingRag, setSyncingRag] = useState(false);
  const [verifyingStatus, setVerifyingStatus] = useState(false);
  const [bootstrapping, setBootstrapping] = useState(true);
  const [audioErrorIds, setAudioErrorIds] = useState<Record<number, boolean>>({});
  const [mediaErrorKeys, setMediaErrorKeys] = useState<Record<string, boolean>>({});
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const { recording, transcribing, voiceError, clearVoiceError, startRecording, stopRecording } =
    useVoiceIO((transcript) => {
      setPromptInput((prev) => (prev ? `${prev} ${transcript}` : transcript));
    });

  const bootstrapDoneRef = useRef(false);

  const refreshRagSyncStatus = useCallback(async () => {
    try {
      const syncData = await aiService.getRagSyncStatus();
      setRagSyncStatus(syncData);
    } catch {
      // Non-blocking when sync status endpoint is unavailable
    }
  }, []);

  const loadBootstrap = useCallback(async () => {
    setBootstrapping(true);
    try {
      const syncPromise = refreshRagSyncStatus();
      const [st, list] = await Promise.all([
        aiService.getStatus(),
        aiService.listConversations(),
      ]);
      setStatus(st);
      setConversations(list);
      if (list.length > 0 && !bootstrapDoneRef.current) {
        const detail = await aiService.getConversation(list[0].id);
        setActiveConversation(detail);
      }
      bootstrapDoneRef.current = true;
      await syncPromise;
    } catch (err) {
      setErrorMsg(err instanceof ApiRequestError ? err.message : 'Unable to load AI assistant.');
    } finally {
      setBootstrapping(false);
    }
  }, [refreshRagSyncStatus]);

  useEffect(() => {
    void loadBootstrap();
    return () => {
      chatAbortRef.current?.abort();
      uploadAbortRef.current?.abort();
    };
  }, [loadBootstrap]);

  const handleRefreshProviderHealth = async () => {
    setVerifyingStatus(true);
    try {
      const fresh = await aiService.getStatus(true, true);
      setStatus(fresh);
      if (fresh.llmConfigured && fresh.llmVerified === false) {
        pushToast('warning', fresh.llmError || 'Configured LLM provider check failed.');
      } else if (fresh.llmConfigured && fresh.llmVerified) {
        pushToast('success', `Verified ${fresh.llmProvider} provider health.`);
      }
    } catch (err) {
      pushToast('error', err instanceof ApiRequestError ? err.message : 'Unable to verify AI status.');
    } finally {
      setVerifyingStatus(false);
    }
  };

  const handleCancelRequest = () => {
    chatAbortRef.current?.abort();
    uploadAbortRef.current?.abort();
  };

  const handleSelectConversation = async (id: number) => {
    setErrorMsg(null);
    setAudioErrorIds({});
    try {
      const detail = await aiService.getConversation(id);
      setActiveConversation(detail);
    } catch (err) {
      setErrorMsg(err instanceof ApiRequestError ? err.message : 'Failed to open chat.');
    }
  };

  const handleNewChat = () => {
    setActiveConversation(null);
    setPendingAttachments([]);
    setAudioErrorIds({});
    setErrorMsg(null);
  };

  const handleDeleteConversation = async (id: number) => {
    try {
      await aiService.deleteConversation(id);
      const nextList = conversations.filter((c) => c.id !== id);
      setConversations(nextList);
      if (activeConversation?.id === id) {
        setActiveConversation(null);
      }
      pushToast('info', 'Conversation deleted.');
    } catch (err) {
      pushToast('error', err instanceof ApiRequestError ? err.message : 'Failed to delete chat.');
    }
  };

  const handleFileUpload = async (file: File, kind: 'image' | 'video' | 'pdf' | 'text') => {
    setErrorMsg(null);
    const check =
      kind === 'image'
        ? validateImageFile(file)
        : kind === 'video'
          ? validateVideoFile(file)
          : kind === 'pdf'
            ? validatePdfFile(file)
            : validateTextDocFile(file);
    if (!check.valid) {
      setErrorMsg(check.error ?? 'Unsupported file.');
      return;
    }

    uploadAbortRef.current?.abort();
    const controller = new AbortController();
    uploadAbortRef.current = controller;
    setUploading(true);
    try {
      const meta = await aiService.uploadDocument(
        file,
        activeConversation?.id ?? null,
        controller.signal
      );
      setPendingAttachments((prev) => [...prev, meta]);
      pushToast('success', `${meta.filename} uploaded and ready for AI context.`);
      void refreshRagSyncStatus();
    } catch (err) {
      if (controller.signal.aborted) {
        pushToast('info', 'File upload cancelled.');
      } else {
        setErrorMsg(err instanceof ApiRequestError ? err.message : 'Attachment upload failed.');
      }
    } finally {
      if (uploadAbortRef.current === controller) {
        uploadAbortRef.current = null;
      }
      setUploading(false);
    }
  };

  const handleSyncRag = async () => {
    setErrorMsg(null);
    setSyncingRag(true);
    try {
      const res = await aiService.triggerRagSync();
      await refreshRagSyncStatus();
      if (res.failed > 0) {
        pushToast(
          'warning',
          `RAG sync finished with ${res.failed} failed job(s) (${res.completed} completed).`
        );
      } else {
        pushToast(
          'success',
          `RAG index synchronized (${res.completed} completed, ${res.enqueued} queued).`
        );
      }
    } catch (err) {
      const msg = err instanceof ApiRequestError ? err.message : 'RAG synchronization failed.';
      setErrorMsg(msg);
      pushToast('error', msg);
    } finally {
      setSyncingRag(false);
    }
  };

  const handleSendMessage = async (e: FormEvent) => {
    e.preventDefault();
    setErrorMsg(null);
    const text = promptInput.trim();
    if (!text || thinking) return;

    chatAbortRef.current?.abort();
    const controller = new AbortController();
    chatAbortRef.current = controller;
    setThinking(true);
    try {
      const res = await aiService.sendChat(
        {
          conversationId: activeConversation?.id ?? null,
          message: text,
          attachmentDocumentIds: pendingAttachments.map((a) => a.documentId),
          requestAudioResponse,
          useWebSearch,
        },
        controller.signal
      );

      setPromptInput('');
      setPendingAttachments([]);
      if (res.ttsWarning) {
        pushToast('warning', res.ttsWarning);
      }
      const [detail, list] = await Promise.all([
        aiService.getConversation(res.conversationId),
        aiService.listConversations(),
      ]);
      setActiveConversation(detail);
      setConversations(list);
    } catch (err) {
      if (controller.signal.aborted) {
        pushToast('info', 'AI request cancelled.');
      } else {
        setErrorMsg(
          err instanceof ApiRequestError
            ? err.message
            : 'AI Assistant could not generate a response.'
        );
      }
    } finally {
      if (chatAbortRef.current === controller) {
        chatAbortRef.current = null;
      }
      setThinking(false);
    }
  };

  const canUploadImage = Boolean(
    !status ||
      status.visionSupported ||
      status.ocrAvailable ||
      (status.llmConfigured && status.visionSupported !== false)
  );
  const canUploadVideo = Boolean(status?.videoSupported);

  return (
    <BankingLayout>
      <div className="space-y-5">
        <div className="flex justify-center">
          <ModuleIconBadge module="ai" label="AI Assistant" />
        </div>

        {status && !status.llmConfigured && (
          <AlertBanner
            tone="warning"
            title="External LLM Provider Not Configured (BLOCKED)"
            message="Configure LLM_PROVIDER, LLM_API_KEY, and LLM_MODEL in backend .env to enable live AI completions. Document uploads & SQLite FTS5 indexing remain functional; no simulated AI responses are generated."
          />
        )}

        {status && status.llmConfigured && status.llmVerified === false && (
          <AlertBanner
            tone="warning"
            title="LLM Provider Health Check Failed"
            message={
              status.llmError ||
              `Configured ${status.llmProvider} provider could not be verified. Check backend API credentials or model availability.`
            }
          />
        )}

        {ragSyncStatus && ragSyncStatus.counts.failed > 0 && (
          <AlertBanner
            tone="error"
            title="RAG Synchronization Error"
            message={
              ragSyncStatus.jobs
                .filter((job) => job.status === 'failed')
                .map((job) => `${job.sourceKey}: ${job.errorMessage || 'Sync failed'}`)
                .join(' | ') ||
              `${ragSyncStatus.counts.failed} RAG sync job(s) failed. Click Retry RAG Sync to reprocess.`
            }
          />
        )}

        {(errorMsg || voiceError) && (
          <div className="space-y-2">
            <AlertBanner
              tone="error"
              title="AI Assistant Notice"
              message={errorMsg || voiceError || ''}
            />
            {voiceError && (
              <Button variant="secondary" size="sm" onClick={clearVoiceError}>
                Dismiss Voice Notice
              </Button>
            )}
          </div>
        )}

        <WatermarkCard className="overflow-hidden p-5 sm:p-6">
          {/* Card Header matching Reference #18 */}
          <div className="mb-5 flex flex-wrap items-center justify-between gap-3 border-b border-mockstra-border/70 pb-4">
            <div className="flex items-center gap-2.5">
              <Bot size={20} className="text-mockstra-ink" />
              <h2 className="text-lg font-extrabold text-mockstra-ink">AI Assistant</h2>
              <span
                className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[11px] font-bold ${
                  status?.llmConfigured
                    ? status.llmVerified === false
                      ? 'bg-mockstra-warning/15 text-mockstra-ink'
                      : 'bg-mockstra-success/10 text-mockstra-success'
                    : 'bg-mockstra-warning/15 text-mockstra-ink'
                }`}
              >
                <span
                  className={`h-2 w-2 rounded-full ${
                    status?.llmConfigured
                      ? status.llmVerified === false
                        ? 'bg-mockstra-warning'
                        : 'bg-mockstra-success'
                      : 'bg-mockstra-warning'
                  }`}
                />
                {!status && bootstrapping
                  ? 'Checking status...'
                  : status?.llmConfigured
                    ? status.llmVerified === true
                      ? `Connected & Verified (${status.llmProvider})`
                      : status.llmVerified === false
                        ? `Provider Check Failed (${status.llmProvider})`
                        : `Connected (${status.llmProvider})`
                    : 'Setup Required'}
              </span>
              <button
                type="button"
                aria-label="Verify AI provider health"
                title="Re-verify AI provider health"
                disabled={verifyingStatus}
                onClick={() => void handleRefreshProviderHealth()}
                className="rounded-lg p-1 text-mockstra-muted transition hover:bg-mockstra-bg-alt hover:text-mockstra-ink disabled:opacity-50"
              >
                <RefreshCw size={13} className={verifyingStatus ? 'animate-spin' : ''} />
              </button>
            </div>

            <Button
              variant="gradient"
              size="sm"
              leftIcon={<MessageSquarePlus size={15} />}
              onClick={handleNewChat}
            >
              + New Chat
            </Button>
          </div>

          <div className="grid gap-5 lg:grid-cols-12">
            {/* Inner Left Panel: Real SQLite Chat History & Voice Controls */}
            <aside className="flex flex-col justify-between space-y-4 rounded-2xl border border-mockstra-border/80 bg-mockstra-bg-alt/50 p-4 lg:col-span-4">
              <div className="space-y-3">
                <h3 className="text-sm font-extrabold text-mockstra-ink">Chat History</h3>

                {bootstrapping && conversations.length === 0 ? (
                  <p className="text-xs text-mockstra-muted">Loading conversations...</p>
                ) : conversations.length === 0 ? (
                  <div className="space-y-2">
                    <p className="text-xs text-mockstra-muted">
                      No saved conversations yet. Try starting with a prompt below:
                    </p>
                    <div className="space-y-1.5">
                      {SUGGESTED_STARTER_TOPICS.map((topic) => (
                        <button
                          key={topic}
                          type="button"
                          onClick={() => setPromptInput(topic)}
                          className="w-full rounded-xl border border-mockstra-border bg-white px-3 py-2 text-left text-xs font-semibold text-mockstra-ink transition hover:border-mockstra-purple/60"
                        >
                          {topic}
                        </button>
                      ))}
                    </div>
                  </div>
                ) : (
                  <ul className="space-y-1.5">
                    {conversations.map((conv) => {
                      const active = activeConversation?.id === conv.id;
                      return (
                        <li key={conv.id} className="flex items-center gap-1">
                          <button
                            type="button"
                            onClick={() => void handleSelectConversation(conv.id)}
                            className={`flex-1 truncate rounded-xl px-3 py-2 text-left text-xs font-semibold transition ${
                              active
                                ? 'bg-mockstra-gradient text-mockstra-ink shadow-soft'
                                : 'bg-white text-mockstra-ink hover:bg-mockstra-bg-alt'
                            }`}
                          >
                            {conv.title}
                          </button>
                          <button
                            type="button"
                            aria-label={`Delete conversation ${conv.title}`}
                            onClick={() => void handleDeleteConversation(conv.id)}
                            className="rounded-lg p-1.5 text-mockstra-muted transition hover:bg-mockstra-danger/10 hover:text-mockstra-danger"
                          >
                            <Trash2 size={14} />
                          </button>
                        </li>
                      );
                    })}
                  </ul>
                )}
              </div>

              <div className="space-y-2 border-t border-mockstra-border/70 pt-3">
                <Button
                  variant={recording ? 'danger' : 'secondary'}
                  fullWidth
                  size="sm"
                  disabled={!status?.sttConfigured}
                  leftIcon={recording ? <MicOff size={15} /> : <Mic size={15} />}
                  loading={transcribing}
                  onClick={() => (recording ? stopRecording() : void startRecording())}
                >
                  {recording ? 'Stop Voice Recording' : 'Voice Assistant'}
                </Button>
                <p className="text-[11px] text-mockstra-muted">
                  STT: {status?.sttConfigured ? 'Ready' : 'Requires VOICE_STT_PROVIDER'} • TTS:{' '}
                  {status?.ttsConfigured
                    ? status.ttsVerified === false
                      ? `Warning (${status.ttsError || 'Unavailable'})`
                      : 'Ready'
                    : 'Requires VOICE_TTS_PROVIDER'}
                </p>
                <p className="text-[11px] text-mockstra-muted">
                  Vision (Images):{' '}
                  {status?.visionSupported
                    ? 'Ready'
                    : status?.ocrAvailable
                      ? 'OCR Text Only'
                      : 'Unavailable'}{' '}
                  • Video:{' '}
                  {status?.videoSupported
                    ? 'Ready (MP4/WebM/MOV)'
                    : 'Unavailable (Requires Gemini)'}
                </p>
                <p className="text-[11px] text-mockstra-muted">
                  RAG:{' '}
                  {status?.embeddingConfigured
                    ? `Semantic (${status.embeddingMode})`
                    : 'SQLite FTS5 Keyword Only (Semantic Embeddings Unconfigured)'}
                </p>
                <p className="text-[11px] text-mockstra-muted">
                  OCR:{' '}
                  {status?.ocrAvailable
                    ? `Ready (${status.ocrEngine || 'tesseract'})`
                    : 'Unavailable (Digital PDF/Text Supported)'}
                </p>
                <p className="text-[11px] text-mockstra-muted">
                  Web Search:{' '}
                  {status?.webSearchConfigured ? 'Ready' : 'Requires WEB_SEARCH_PROVIDER'}
                </p>

                <div className="space-y-2 border-t border-mockstra-border/70 pt-2.5">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-bold text-mockstra-ink">RAG Sync Status</span>
                    {ragSyncStatus && ((ragSyncStatus.staleChunks ?? 0) > 0 || ragSyncStatus.needsReindex) ? (
                      <Badge tone="warning">
                        Stale ({ragSyncStatus.staleChunks ?? 0})
                      </Badge>
                    ) : ragSyncStatus &&
                      ragSyncStatus.counts.failed === 0 &&
                      ragSyncStatus.counts.pending === 0 &&
                      ragSyncStatus.counts.completed > 0 ? (
                      <Badge tone="success">Synced</Badge>
                    ) : null}
                  </div>

                  {ragSyncStatus?.targetEmbeddingModel && (
                    <p className="text-[11px] text-mockstra-muted">
                      Active Model: <span className="font-semibold text-mockstra-ink">{ragSyncStatus.targetEmbeddingModel}</span>
                    </p>
                  )}

                  <div className="grid grid-cols-3 gap-1.5 text-center text-[11px]">
                    <div className="rounded-lg border border-mockstra-border bg-white px-2 py-1">
                      <span className="block font-bold text-mockstra-success">
                        {ragSyncStatus?.counts.completed ?? 0}
                      </span>
                      <span className="text-mockstra-muted">Completed</span>
                    </div>
                    <div className="rounded-lg border border-mockstra-border bg-white px-2 py-1">
                      <span className="block font-bold text-mockstra-ink">
                        {ragSyncStatus?.counts.pending ?? 0}
                      </span>
                      <span className="text-mockstra-muted">Pending</span>
                    </div>
                    <div className="rounded-lg border border-mockstra-border bg-white px-2 py-1">
                      <span
                        className={`block font-bold ${
                          (ragSyncStatus?.counts.failed ?? 0) > 0
                            ? 'text-mockstra-danger'
                            : 'text-mockstra-muted'
                        }`}
                      >
                        {ragSyncStatus?.counts.failed ?? 0}
                      </span>
                      <span className="text-mockstra-muted">Failed</span>
                    </div>
                  </div>

                  {ragSyncStatus && ((ragSyncStatus.staleChunks ?? 0) > 0 || ragSyncStatus.needsReindex) && (
                    <p className="text-[11px] font-semibold text-[#8C5B12]">
                      {ragSyncStatus.staleChunks ?? 0} stale chunk(s) differ from{' '}
                      {ragSyncStatus.targetEmbeddingModel || 'active model'}. Reindex recommended.
                    </p>
                  )}

                  <Button
                    variant="secondary"
                    fullWidth
                    size="sm"
                    loading={syncingRag}
                    leftIcon={<RefreshCw size={14} />}
                    onClick={() => void handleSyncRag()}
                  >
                    {(ragSyncStatus?.counts.failed ?? 0) > 0 ? 'Retry RAG Sync' : 'Sync RAG Index'}
                  </Button>
                </div>
              </div>
            </aside>

            {/* Inner Right Panel: Chat Messages & Composer */}
            <div className="flex min-h-[430px] flex-col justify-between space-y-4 lg:col-span-8">
              <div className="flex-1 space-y-4 overflow-y-auto pr-1">
                {!activeConversation || activeConversation.messages.length === 0 ? (
                  <div className="flex h-full min-h-[260px] flex-col items-center justify-center rounded-2xl border border-dashed border-mockstra-border/80 bg-white/70 p-6 text-center">
                    <Bot size={32} className="mb-2 text-mockstra-ink" />
                    <p className="text-sm font-bold text-mockstra-ink">
                      Ask Mockstra AI or upload a banking PDF / image
                    </p>
                    <p className="mt-1 max-w-md text-xs text-mockstra-muted">
                      Uploaded documents are stored as SQLite BLOBs and indexed in SQLite FTS5 for
                      cited source retrieval across your Mockstra conversations.
                    </p>
                  </div>
                ) : (
                  activeConversation.messages.map((msg) => (
                    <div
                      key={msg.id}
                      className={`flex flex-col ${
                        msg.role === 'user' ? 'items-end' : 'items-start'
                      }`}
                    >
                      <div
                        className={`min-w-0 max-w-[90%] break-words rounded-2xl border p-4 text-sm shadow-soft ${
                          msg.role === 'user'
                            ? 'border-mockstra-purple/40 bg-mockstra-gradient-subtle text-mockstra-ink'
                            : 'border-mockstra-border bg-white/95 text-mockstra-ink'
                        }`}
                      >
                        <p className="whitespace-pre-wrap break-words leading-relaxed">
                          {msg.contentText}
                        </p>

                        {msg.attachments.length > 0 && (
                          <div className="mt-2.5 flex flex-col gap-2">
                            <div className="flex flex-wrap gap-2">
                              {msg.attachments.map((att) => {
                                const mediaUrl = resolveAttachmentMediaUrl(att);
                                const mediaKey = `msg-${msg.id}-att-${att.documentId}`;
                                const hasErr = Boolean(mediaErrorKeys[mediaKey]);
                                if (att.docKind === 'image' && mediaUrl && !hasErr) {
                                  return (
                                    <div
                                      key={att.documentId}
                                      className="overflow-hidden rounded-xl border border-mockstra-border bg-white p-1.5"
                                    >
                                      <img
                                        src={mediaUrl}
                                        alt={att.filename}
                                        crossOrigin="use-credentials"
                                        onError={() =>
                                          setMediaErrorKeys((prev) => ({
                                            ...prev,
                                            [mediaKey]: true,
                                          }))
                                        }
                                        className="max-h-48 max-w-[240px] rounded-lg object-contain"
                                      />
                                      <p className="mt-1 truncate text-[11px] font-semibold text-mockstra-muted">
                                        {att.filename} ({formatBytes(att.byteSize)})
                                      </p>
                                    </div>
                                  );
                                }
                                if (att.docKind === 'video' && mediaUrl && !hasErr) {
                                  return (
                                    <div
                                      key={att.documentId}
                                      className="overflow-hidden rounded-xl border border-mockstra-border bg-white p-1.5"
                                    >
                                      <video
                                        controls
                                        preload="metadata"
                                        crossOrigin="use-credentials"
                                        src={mediaUrl}
                                        onError={() =>
                                          setMediaErrorKeys((prev) => ({
                                            ...prev,
                                            [mediaKey]: true,
                                          }))
                                        }
                                        className="max-h-56 w-full max-w-xs rounded-lg bg-black"
                                      />
                                      <p className="mt-1 truncate text-[11px] font-semibold text-mockstra-muted">
                                        {att.filename} ({formatBytes(att.byteSize)})
                                      </p>
                                    </div>
                                  );
                                }
                                return (
                                  <span
                                    key={att.documentId}
                                    className="inline-flex items-center gap-1 rounded-lg border border-mockstra-border bg-white px-2.5 py-1 text-[11px] font-semibold text-mockstra-ink"
                                  >
                                    {att.docKind === 'video' ? (
                                      <Film size={12} />
                                    ) : att.docKind === 'image' ? (
                                      <ImageIcon size={12} />
                                    ) : (
                                      <FileText size={12} />
                                    )}
                                    {att.filename} ({formatBytes(att.byteSize)})
                                  </span>
                                );
                              })}
                            </div>
                          </div>
                        )}

                        {msg.audioUrl && (
                          <div className="mt-3 flex flex-wrap items-center gap-2 rounded-xl border border-mockstra-border bg-mockstra-bg-alt/60 px-3 py-2">
                            <Volume2 size={15} className="shrink-0 text-mockstra-ink" />
                            <audio
                              controls
                              preload="metadata"
                              crossOrigin="use-credentials"
                              src={resolveApiUrl(msg.audioUrl)}
                              onError={() =>
                                setAudioErrorIds((prev) => ({ ...prev, [msg.id]: true }))
                              }
                              onLoadedMetadata={() =>
                                setAudioErrorIds((prev) => {
                                  if (!prev[msg.id]) return prev;
                                  const next = { ...prev };
                                  delete next[msg.id];
                                  return next;
                                })
                              }
                              className="h-8 w-full max-w-xs"
                            />
                            {audioErrorIds[msg.id] ? (
                              <span className="text-[11px] font-semibold text-mockstra-danger">
                                Audio playback unavailable
                              </span>
                            ) : (
                              msg.audioDurationSec != null && (
                                <span className="text-[11px] font-medium text-mockstra-muted">
                                  ~{msg.audioDurationSec}s
                                </span>
                              )
                            )}
                          </div>
                        )}

                        {msg.sourceReferences.length > 0 && (
                          <div className="mt-3 flex flex-wrap items-center gap-1.5 border-t border-mockstra-border/60 pt-2.5">
                            <span className="text-[11px] font-bold text-mockstra-muted">
                              Source References:
                            </span>
                            {msg.sourceReferences.map((cit, idx) => {
                              if (cit.sourceType === 'web_search') {
                                const safeLink = parseSafeWebSourceUrl(cit.url);
                                if (safeLink) {
                                  return (
                                    <a
                                      key={`${msg.id}-cit-${idx}`}
                                      href={safeLink.href}
                                      target="_blank"
                                      rel="noopener noreferrer"
                                      title={
                                        cit.excerpt
                                          ? `${safeLink.href} — ${cit.excerpt}`
                                          : safeLink.href
                                      }
                                      className="inline-flex items-center gap-1.5 rounded-lg border border-mockstra-border bg-mockstra-bg-alt px-2.5 py-1 text-[11px] font-semibold text-mockstra-ink underline decoration-mockstra-purple/60 underline-offset-2 transition hover:border-mockstra-purple/70 hover:bg-white"
                                    >
                                      <Globe size={11} className="shrink-0" />
                                      <span>{cit.filename}</span>
                                      <span className="text-mockstra-muted">
                                        ({safeLink.domain}
                                        {cit.publishedDate ? ` • ${cit.publishedDate}` : ''})
                                      </span>
                                    </a>
                                  );
                                }
                                return (
                                  <span
                                    key={`${msg.id}-cit-${idx}`}
                                    title={cit.excerpt || undefined}
                                    className="inline-flex items-center gap-1 rounded-lg border border-mockstra-border bg-mockstra-bg-alt px-2.5 py-1 text-[11px] font-semibold text-mockstra-ink"
                                  >
                                    <Globe size={11} className="shrink-0" />
                                    {cit.filename}
                                  </span>
                                );
                              }
                              if (cit.sourceType === 'live_account_record') {
                                return (
                                  <span
                                    key={`${msg.id}-cit-${idx}`}
                                    title={cit.excerpt || undefined}
                                    className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-300 bg-emerald-50/70 px-2.5 py-1 text-[11px] font-semibold text-emerald-900"
                                  >
                                    <ShieldCheck size={11} className="shrink-0 text-emerald-700" />
                                    <span>{cit.filename}</span>
                                  </span>
                                );
                              }
                              return (
                                <span
                                  key={`${msg.id}-cit-${idx}`}
                                  title={cit.excerpt || undefined}
                                  className="inline-flex items-center gap-1 rounded-lg border border-mockstra-border bg-mockstra-bg-alt px-2.5 py-1 text-[11px] font-semibold text-mockstra-ink"
                                >
                                  <FileText size={11} className="shrink-0" />
                                  {cit.filename}
                                  {cit.pageNumber ? ` • Page ${cit.pageNumber}` : ''}
                                </span>
                              );
                            })}
                          </div>
                        )}
                      </div>
                    </div>
                  ))
                )}

                {(thinking || uploading) && (
                  <div className="flex flex-wrap items-center gap-2">
                    <p className="text-xs font-semibold text-mockstra-muted">
                      {uploading
                        ? 'Uploading & processing attachment...'
                        : 'Thinking... Mockstra AI is replying...'}
                    </p>
                    <Button
                      type="button"
                      variant="secondary"
                      size="sm"
                      aria-label="Cancel AI request"
                      leftIcon={<XCircle size={13} />}
                      onClick={handleCancelRequest}
                    >
                      Cancel
                    </Button>
                  </div>
                )}
              </div>

              {/* Pending uploaded documents waiting to attach to next prompt */}
              {pendingAttachments.length > 0 && (
                <div className="flex flex-wrap items-center gap-2">
                  {pendingAttachments.map((att) => {
                    const mediaUrl = resolveAttachmentMediaUrl(att);
                    const pendingKey = `pending-${att.documentId}`;
                    const hasErr = Boolean(mediaErrorKeys[pendingKey]);
                    return (
                      <div
                        key={att.documentId}
                        className="inline-flex items-center gap-2 rounded-2xl border border-mockstra-purple/40 bg-mockstra-purple/10 px-3 py-1.5 text-xs font-semibold text-mockstra-ink"
                      >
                        {att.docKind === 'image' && mediaUrl && !hasErr ? (
                          <img
                            src={mediaUrl}
                            alt={att.filename}
                            crossOrigin="use-credentials"
                            onError={() =>
                              setMediaErrorKeys((prev) => ({ ...prev, [pendingKey]: true }))
                            }
                            className="h-10 w-10 rounded-lg border border-mockstra-border object-cover"
                          />
                        ) : att.docKind === 'video' && mediaUrl && !hasErr ? (
                          <video
                            controls
                            preload="metadata"
                            crossOrigin="use-credentials"
                            src={mediaUrl}
                            onError={() =>
                              setMediaErrorKeys((prev) => ({ ...prev, [pendingKey]: true }))
                            }
                            className="h-16 w-28 rounded-lg border border-mockstra-border bg-black"
                          />
                        ) : att.docKind === 'video' ? (
                          <Film size={13} />
                        ) : att.docKind === 'image' ? (
                          <ImageIcon size={13} />
                        ) : (
                          <FileText size={12} />
                        )}
                        <span className="max-w-[180px] truncate">
                          {att.filename} ({formatBytes(att.byteSize)})
                        </span>
                        <button
                          type="button"
                          aria-label={`Remove ${att.filename}`}
                          onClick={() =>
                            setPendingAttachments((prev) =>
                              prev.filter((item) => item.documentId !== att.documentId)
                            )
                          }
                          className="rounded-full p-0.5 text-mockstra-muted transition hover:bg-white/80 hover:text-mockstra-danger"
                        >
                          <X size={12} />
                        </button>
                      </div>
                    );
                  })}
                </div>
              )}

              {/* Bottom Composer Bar */}
              <form
                onSubmit={handleSendMessage}
                className="space-y-2 rounded-2xl border border-mockstra-border bg-white p-2.5 shadow-soft"
              >
                <div className="flex flex-wrap items-center gap-2 px-1">
                  <label
                    title={
                      status?.ttsConfigured
                        ? 'Generate spoken audio reply for assistant message'
                        : 'Configure VOICE_TTS_PROVIDER and VOICE_TTS_API_KEY in backend/.env'
                    }
                    className={`inline-flex items-center gap-1.5 text-[11px] font-semibold ${
                      status?.ttsConfigured ? 'text-mockstra-ink' : 'text-mockstra-muted'
                    }`}
                  >
                    <input
                      type="checkbox"
                      checked={requestAudioResponse}
                      disabled={!status?.ttsConfigured}
                      onChange={(e) => setRequestAudioResponse(e.target.checked)}
                    />
                    <Volume2 size={12} />
                    <span>Voice Reply (TTS)</span>
                  </label>
                  <label
                    title={
                      status?.webSearchConfigured
                        ? 'Include live web search citations via configured search provider'
                        : 'Configure WEB_SEARCH_PROVIDER and WEB_SEARCH_API_KEY in backend/.env'
                    }
                    className={`inline-flex items-center gap-1.5 text-[11px] font-semibold ${
                      status?.webSearchConfigured ? 'text-mockstra-ink' : 'text-mockstra-muted'
                    }`}
                  >
                    <input
                      type="checkbox"
                      checked={useWebSearch}
                      disabled={!status?.webSearchConfigured}
                      onChange={(e) => setUseWebSearch(e.target.checked)}
                    />
                    <Globe size={12} />
                    <span>Web Search</span>
                  </label>
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  <input
                    ref={imageInputRef}
                    type="file"
                    accept="image/jpeg,image/png,image/webp"
                    className="hidden"
                    onChange={(e) => {
                      const f = e.target.files?.[0];
                      e.target.value = '';
                      if (f) void handleFileUpload(f, 'image');
                    }}
                  />
                  <input
                    ref={videoInputRef}
                    type="file"
                    accept="video/mp4,video/webm,video/quicktime,.mp4,.webm,.mov"
                    className="hidden"
                    onChange={(e) => {
                      const f = e.target.files?.[0];
                      e.target.value = '';
                      if (f) void handleFileUpload(f, 'video');
                    }}
                  />
                  <input
                    ref={pdfInputRef}
                    type="file"
                    accept=".pdf,application/pdf"
                    className="hidden"
                    onChange={(e) => {
                      const f = e.target.files?.[0];
                      e.target.value = '';
                      if (f) void handleFileUpload(f, 'pdf');
                    }}
                  />
                  <input
                    ref={textInputRef}
                    type="file"
                    accept=".txt,.md,text/plain,text/markdown"
                    className="hidden"
                    onChange={(e) => {
                      const f = e.target.files?.[0];
                      e.target.value = '';
                      if (f) void handleFileUpload(f, 'text');
                    }}
                  />

                  {canUploadImage && (
                    <Button
                      variant="secondary"
                      size="sm"
                      leftIcon={<ImageIcon size={14} />}
                      loading={uploading}
                      onClick={() => imageInputRef.current?.click()}
                    >
                      Image
                    </Button>
                  )}
                  {canUploadVideo && (
                    <Button
                      variant="secondary"
                      size="sm"
                      leftIcon={<Film size={14} />}
                      loading={uploading}
                      onClick={() => videoInputRef.current?.click()}
                    >
                      Video
                    </Button>
                  )}
                  <Button
                    variant="secondary"
                    size="sm"
                    leftIcon={<FileText size={14} />}
                    loading={uploading}
                    onClick={() => pdfInputRef.current?.click()}
                  >
                    PDF
                  </Button>
                  <Button
                    variant="secondary"
                    size="sm"
                    leftIcon={<FileText size={14} />}
                    loading={uploading}
                    onClick={() => textInputRef.current?.click()}
                  >
                    Text
                  </Button>

                  <input
                    type="text"
                    aria-label="Ask Mockstra AI"
                    placeholder="Ask Mockstra AI or upload a document..."
                    value={promptInput}
                    onChange={(e) => setPromptInput(e.target.value)}
                    className="min-w-[180px] flex-1 bg-transparent px-2 py-1.5 text-sm text-mockstra-ink placeholder:text-mockstra-muted focus:outline-none"
                  />

                  <Button
                    variant="ghost"
                    size="sm"
                    disabled={!status?.sttConfigured || transcribing}
                    loading={transcribing}
                    aria-label={recording ? 'Stop voice recording' : 'Start voice recording'}
                    onClick={() => (recording ? stopRecording() : void startRecording())}
                  >
                    {recording ? <MicOff size={16} /> : <Mic size={16} />}
                  </Button>

                  <Button
                    type="submit"
                    variant="gradient"
                    size="sm"
                    loading={thinking}
                    disabled={!promptInput.trim()}
                    aria-label="Send message"
                    leftIcon={<Send size={14} />}
                  >
                    Send
                  </Button>
                </div>
              </form>
            </div>
          </div>
        </WatermarkCard>
      </div>
    </BankingLayout>
  );
}
