import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { AuthProvider } from '@/context/AuthContext';
import { CardApplicationProvider } from '@/context/CardApplicationContext';
import { NotificationProvider } from '@/context/NotificationContext';
import { RegistrationProvider } from '@/context/RegistrationContext';
import { ToastProvider } from '@/context/ToastContext';
import { AppRoutes } from '@/routes/AppRouter';
import { aiService } from '@/services/aiService';
import { ApiRequestError } from '@/services/apiClient';
import { authService } from '@/services/authService';
import { dashboardService } from '@/services/dashboardService';
import { notificationService } from '@/services/notificationService';
import type { AuthenticatedSession, DashboardSummary } from '@/types';

const SAMPLE_SESSION: AuthenticatedSession = {
  customerId: 1,
  customerCode: 'MCUST-0001',
  email: 'rag.ui@example.com',
  role: 'customer',
  fullName: 'Ananya Verma',
  csrfToken: 'csrf-rag-ui',
  emailVerified: true,
  expiresAt: '2027-01-01T00:00:00.000Z',
};

const SAMPLE_DASHBOARD: DashboardSummary = {
  profile: {
    customerId: 1,
    customerCode: 'MCUST-0001',
    email: 'rag.ui@example.com',
    emailVerified: true,
    emailVerifiedAt: '2026-12-01T10:00:00.000Z',
    firstName: 'Ananya',
    middleName: '',
    lastName: 'Verma',
    fullName: 'Ananya Verma',
    gender: 'Female',
    dateOfBirth: '1998-08-15',
    age: 28,
    mobileNumber: '+91 9876543210',
    currentAddress: {
      id: 1,
      addressType: 'current',
      houseNumber: '42B',
      streetArea: 'MG Road',
      city: 'Bengaluru',
      district: 'Bengaluru Urban',
      state: 'Karnataka',
      sameAsCurrent: true,
      updatedAt: '2026-12-01T10:00:00.000Z',
    },
    permanentAddress: {
      id: 2,
      addressType: 'permanent',
      houseNumber: '42B',
      streetArea: 'MG Road',
      city: 'Bengaluru',
      district: 'Bengaluru Urban',
      state: 'Karnataka',
      sameAsCurrent: true,
      updatedAt: '2026-12-01T10:00:00.000Z',
    },
    profilePhotoUrl: null,
    pdfAttachment: null,
    signature: {
      signatureType: 'type',
      typedText: 'Ananya Verma',
      fontFamily: 'Caveat',
      imageUrl: null,
      imageMimeType: null,
      updatedAt: '2026-12-01T10:00:00.000Z',
    },
    recoveryQuestionsConfigured: true,
    createdAt: '2026-12-01T10:00:00.000Z',
  },
  account: {
    id: 1,
    customerId: 1,
    accountNumber: '4829163750280001',
    mockIfscCode: 'MOCK0000001',
    accountType: 'savings',
    currency: 'INR',
    balancePaise: 500_000,
    status: 'active',
    deactivatedAt: null,
    deactivationReason: null,
    dailyWithdrawalLimitPaise: 10_000_000,
    dailyTransferLimitPaise: 25_000_000,
    createdAt: '2026-12-01T10:00:00.000Z',
    updatedAt: '2026-12-01T10:00:00.000Z',
  },
  cardCounts: { activeCards: 1, deactivatedCards: 0, blockedPinCards: 0, totalCards: 1 },
  kpis: {
    balancePaise: 500_000,
    totalDepositPaise: 500_000,
    totalWithdrawalPaise: 0,
    totalAtmDepositPaise: 0,
    totalAtmWithdrawalPaise: 0,
    totalMoneySentPaise: 0,
    totalMoneyReceivedPaise: 0,
    totalCardCount: 1,
    moneyTransactionCount: 0,
  },
  unreadNotifications: 0,
  primaryCardPreview: null,
};

function renderAiPage() {
  return render(
    <MemoryRouter
      initialEntries={['/ai']}
      future={{ v7_startTransition: true, v7_relativeSplatPath: true }}
    >
      <ToastProvider>
        <AuthProvider>
          <NotificationProvider>
            <RegistrationProvider>
              <CardApplicationProvider>
                <AppRoutes />
              </CardApplicationProvider>
            </RegistrationProvider>
          </NotificationProvider>
        </AuthProvider>
      </ToastProvider>
    </MemoryRouter>
  );
}

describe('MB-22 AI Assistant & RAG Sync Controls UI', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(authService, 'getSession').mockResolvedValue(SAMPLE_SESSION);
    vi.spyOn(dashboardService, 'getSummary').mockResolvedValue(SAMPLE_DASHBOARD);
    vi.spyOn(notificationService, 'list').mockResolvedValue({ items: [], unreadCount: 0 });
    vi.spyOn(aiService, 'listConversations').mockResolvedValue([]);
    vi.spyOn(aiService, 'getStatus').mockResolvedValue({
      llmConfigured: true,
      llmProvider: 'gemini',
      sttConfigured: false,
      ttsConfigured: false,
      webSearchConfigured: false,
      embeddingConfigured: true,
      embeddingMode: 'semantic_remote',
      fts5KeywordSearchAvailable: true,
      ocrAvailable: false,
      ocrEngine: 'unavailable',
    });
  });

  it('displays live RAG sync counts, target model, stale chunk indicator, failed error banner, and Retry RAG Sync workflow', async () => {
    const user = userEvent.setup();
    const syncStatusSpy = vi
      .spyOn(aiService, 'getRagSyncStatus')
      .mockResolvedValueOnce({
        counts: { pending: 1, running: 0, completed: 2, failed: 1 },
        targetEmbeddingModel: 'gemini:text-embedding-004',
        staleChunks: 3,
        totalChunks: 5,
        needsReindex: true,
        jobs: [
          {
            id: 9,
            sourceType: 'document',
            sourceKey: '1:statement.pdf',
            sha256Hex: 'a'.repeat(64),
            status: 'failed',
            attempts: 1,
            maxAttempts: 5,
            nextAttemptAt: null,
            errorMessage: 'EMBEDDING_UPSTREAM_ERROR: Gemini embedding request failed (HTTP 503).',
            checkpoint: { stage: 'failed' },
            updatedAt: '2026-12-24T18:00:00.000Z',
          },
        ],
      })
      .mockResolvedValueOnce({
        counts: { pending: 0, running: 0, completed: 4, failed: 0 },
        targetEmbeddingModel: 'gemini:text-embedding-004',
        staleChunks: 0,
        totalChunks: 5,
        needsReindex: false,
        jobs: [],
      });

    const triggerSpy = vi.spyOn(aiService, 'triggerRagSync').mockResolvedValueOnce({
      enqueued: 2,
      requeuedStale: 1,
      completed: 2,
      failed: 0,
    });

    renderAiPage();

    expect(
      await screen.findByText('Connected (gemini)', {}, { timeout: 8000 })
    ).toBeInTheDocument();
    expect(
      await screen.findByText('Stale (3)', {}, { timeout: 5000 })
    ).toBeInTheDocument();
    expect(screen.getByText('RAG Sync Status')).toBeInTheDocument();
    expect(screen.getByText(/Semantic \(semantic_remote\)/i)).toBeInTheDocument();
    expect(screen.getByText('gemini:text-embedding-004')).toBeInTheDocument();
    expect(
      screen.getByText(/3 stale chunk\(s\) differ from gemini:text-embedding-004/i)
    ).toBeInTheDocument();
    expect(screen.getByText('RAG Synchronization Error')).toBeInTheDocument();
    expect(
      screen.getByText(/1:statement\.pdf: EMBEDDING_UPSTREAM_ERROR: Gemini embedding request failed \(HTTP 503\)\./i)
    ).toBeInTheDocument();

    const retryBtn = screen.getByRole('button', { name: 'Retry RAG Sync' });
    await user.click(retryBtn);

    await waitFor(() => expect(triggerSpy).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(syncStatusSpy).toHaveBeenCalledTimes(2));

    expect(
      await screen.findByText(/RAG index synchronized \(2 completed, 2 queued\)\./i)
    ).toBeInTheDocument();
    expect(screen.getByText('Synced')).toBeInTheDocument();
    expect(screen.queryByText('RAG Synchronization Error')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Sync RAG Index' })).toBeInTheDocument();
  }, 15000);

  it('surfaces error banner and toast when RAG sync trigger fails', async () => {
    const user = userEvent.setup();
    vi.spyOn(aiService, 'getRagSyncStatus').mockResolvedValue({
      counts: { pending: 0, running: 0, completed: 1, failed: 0 },
      targetEmbeddingModel: 'local-hashed-bow-128',
      staleChunks: 0,
      totalChunks: 2,
      needsReindex: false,
      jobs: [],
    });
    vi.spyOn(aiService, 'triggerRagSync').mockRejectedValueOnce(
      new ApiRequestError(
        { code: 'EMBEDDING_UPSTREAM_ERROR', message: 'Embedding service unavailable.' },
        502
      )
    );

    renderAiPage();
    await screen.findByText('local-hashed-bow-128');
    const syncBtn = await screen.findByRole('button', { name: 'Sync RAG Index' });
    await user.click(syncBtn);

    const occurrences = await screen.findAllByText('Embedding service unavailable.');
    expect(occurrences.length).toBeGreaterThanOrEqual(1);
  }, 15000);

  it('uploads a PDF document, refreshes sync status, and renders cited source references on chat', async () => {
    const user = userEvent.setup();
    const syncStatusSpy = vi.spyOn(aiService, 'getRagSyncStatus').mockResolvedValue({
      counts: { pending: 0, running: 0, completed: 1, failed: 0 },
      targetEmbeddingModel: 'local-hashed-bow-128',
      staleChunks: 0,
      totalChunks: 2,
      needsReindex: false,
      jobs: [],
    });
    const uploadSpy = vi.spyOn(aiService, 'uploadDocument').mockResolvedValue({
      documentId: 55,
      filename: 'policy_packet.pdf',
      mimeType: 'application/pdf',
      byteSize: 2048,
      docKind: 'pdf',
      ingestionStatus: 'processed',
    });
    vi.spyOn(aiService, 'sendChat').mockResolvedValue({
      conversationId: 88,
      providerStatus: 'configured',
      userMessage: {
        id: 1,
        conversationId: 88,
        role: 'user',
        contentText: 'What is on page 2?',
        attachments: [
          {
            documentId: 55,
            filename: 'policy_packet.pdf',
            mimeType: 'application/pdf',
            byteSize: 2048,
            docKind: 'pdf',
            ingestionStatus: 'processed',
          },
        ],
        sourceReferences: [],
        audioUrl: null,
        audioDurationSec: null,
        modelProvider: null,
        modelName: null,
        createdAt: '2026-12-24T18:10:00.000Z',
      },
      assistantMessage: {
        id: 2,
        conversationId: 88,
        role: 'assistant',
        contentText: 'Page 2 specifies the Mockstra escrow threshold.',
        attachments: [],
        sourceReferences: [
          {
            documentId: 55,
            filename: 'policy_packet.pdf',
            pageNumber: 2,
            excerpt: 'Mockstra escrow threshold...',
            sourceType: 'rag_document',
          },
        ],
        audioUrl: null,
        audioDurationSec: null,
        modelProvider: 'gemini',
        modelName: 'gemini-2.5-flash',
        createdAt: '2026-12-24T18:10:01.000Z',
      },
    });
    vi.spyOn(aiService, 'getConversation').mockResolvedValue({
      id: 88,
      title: 'What is on page 2?',
      createdAt: '2026-12-24T18:10:00.000Z',
      updatedAt: '2026-12-24T18:10:01.000Z',
      messages: [
        {
          id: 1,
          conversationId: 88,
          role: 'user',
          contentText: 'What is on page 2?',
          attachments: [
            {
              documentId: 55,
              filename: 'policy_packet.pdf',
              mimeType: 'application/pdf',
              byteSize: 2048,
              docKind: 'pdf',
              ingestionStatus: 'processed',
            },
          ],
          sourceReferences: [],
          audioUrl: null,
          audioDurationSec: null,
          modelProvider: null,
          modelName: null,
          createdAt: '2026-12-24T18:10:00.000Z',
        },
        {
          id: 2,
          conversationId: 88,
          role: 'assistant',
          contentText: 'Page 2 specifies the Mockstra escrow threshold.',
          attachments: [],
          sourceReferences: [
            {
              documentId: 55,
              filename: 'policy_packet.pdf',
              pageNumber: 2,
              excerpt: 'Mockstra escrow threshold...',
              sourceType: 'rag_document',
            },
          ],
          audioUrl: null,
          audioDurationSec: null,
          modelProvider: 'gemini',
          modelName: 'gemini-2.5-flash',
          createdAt: '2026-12-24T18:10:01.000Z',
        },
      ],
    });

    const { container } = renderAiPage();
    await screen.findByText('local-hashed-bow-128');

    const pdfInput = container.querySelector('input[accept=".pdf,application/pdf"]') as HTMLInputElement;
    const pdfFile = new File(['%PDF-1.4 mock'], 'policy_packet.pdf', { type: 'application/pdf' });
    await user.upload(pdfInput, pdfFile);

    await waitFor(() => expect(uploadSpy).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(syncStatusSpy).toHaveBeenCalledTimes(2));

    await user.type(screen.getByLabelText('Ask Mockstra AI'), 'What is on page 2?');
    await user.click(screen.getByRole('button', { name: 'Send message' }));

    expect(
      await screen.findByText('Page 2 specifies the Mockstra escrow threshold.')
    ).toBeInTheDocument();
    expect(screen.getByText(/policy_packet\.pdf • Page 2/i)).toBeInTheDocument();
  }, 15000);

  it('enables Web Search & Voice toggles when configured, renders clickable web_search URLs, blocks unsafe URLs, and handles audio error fallback', async () => {
    const user = userEvent.setup();
    vi.spyOn(aiService, 'getStatus').mockResolvedValue({
      llmConfigured: true,
      llmProvider: 'gemini',
      sttConfigured: true,
      ttsConfigured: true,
      webSearchConfigured: true,
      embeddingConfigured: false,
      embeddingMode: 'keyword_fts5_only',
      fts5KeywordSearchAvailable: true,
      ocrAvailable: false,
      ocrEngine: 'unavailable',
    });
    vi.spyOn(aiService, 'getRagSyncStatus').mockResolvedValue({
      counts: { pending: 0, running: 0, completed: 1, failed: 0 },
      targetEmbeddingModel: 'local-hashed-bow-128',
      staleChunks: 0,
      totalChunks: 1,
      needsReindex: false,
      jobs: [],
    });

    const sendChatSpy = vi.spyOn(aiService, 'sendChat').mockResolvedValue({
      conversationId: 99,
      providerStatus: 'configured',
      userMessage: {
        id: 10,
        conversationId: 99,
        role: 'user',
        contentText: 'Latest RBI repo rate guidelines',
        attachments: [],
        sourceReferences: [],
        audioUrl: null,
        audioDurationSec: null,
        modelProvider: null,
        modelName: null,
        createdAt: '2026-12-25T05:00:00.000Z',
      },
      assistantMessage: {
        id: 11,
        conversationId: 99,
        role: 'assistant',
        contentText: 'Here are the latest official web and policy references.',
        attachments: [],
        sourceReferences: [
          {
            documentId: null,
            filename: 'RBI Official Monetary Policy',
            pageNumber: null,
            excerpt: 'Reserve Bank of India policy update.',
            sourceType: 'web_search',
            url: 'https://www.rbi.org.in/scripts/bs_viewcontent.aspx?Id=1234',
          },
          {
            documentId: null,
            filename: 'Unsafe Script Source',
            pageNumber: null,
            excerpt: 'Blocked URL',
            sourceType: 'web_search',
            url: 'javascript:alert(1)',
          },
          {
            documentId: 7,
            filename: 'Mockstra_Policy.md',
            pageNumber: 1,
            excerpt: 'Internal policy guideline.',
            sourceType: 'rag_document',
          },
        ],
        audioUrl: '/api/ai/messages/11/audio',
        audioDurationSec: 12,
        modelProvider: 'gemini',
        modelName: 'gemini-2.5-flash',
        createdAt: '2026-12-25T05:00:02.000Z',
      },
    });

    vi.spyOn(aiService, 'getConversation').mockResolvedValue({
      id: 99,
      title: 'Latest RBI repo rate guidelines',
      createdAt: '2026-12-25T05:00:00.000Z',
      updatedAt: '2026-12-25T05:00:02.000Z',
      messages: [
        {
          id: 10,
          conversationId: 99,
          role: 'user',
          contentText: 'Latest RBI repo rate guidelines',
          attachments: [],
          sourceReferences: [],
          audioUrl: null,
          audioDurationSec: null,
          modelProvider: null,
          modelName: null,
          createdAt: '2026-12-25T05:00:00.000Z',
        },
        {
          id: 11,
          conversationId: 99,
          role: 'assistant',
          contentText: 'Here are the latest official web and policy references.',
          attachments: [],
          sourceReferences: [
            {
              documentId: null,
              filename: 'RBI Official Monetary Policy',
              pageNumber: null,
              excerpt: 'Reserve Bank of India policy update.',
              sourceType: 'web_search',
              url: 'https://www.rbi.org.in/scripts/bs_viewcontent.aspx?Id=1234',
            },
            {
              documentId: null,
              filename: 'Unsafe Script Source',
              pageNumber: null,
              excerpt: 'Blocked URL',
              sourceType: 'web_search',
              url: 'javascript:alert(1)',
            },
            {
              documentId: 7,
              filename: 'Mockstra_Policy.md',
              pageNumber: 1,
              excerpt: 'Internal policy guideline.',
              sourceType: 'rag_document',
            },
          ],
          audioUrl: '/api/ai/messages/11/audio',
          audioDurationSec: 12,
          modelProvider: 'gemini',
          modelName: 'gemini-2.5-flash',
          createdAt: '2026-12-25T05:00:02.000Z',
        },
      ],
    });

    const { container } = renderAiPage();

    expect(await screen.findByText('Web Search: Ready')).toBeInTheDocument();
    const webCheckbox = screen.getByRole('checkbox', { name: /Web Search/i });
    const ttsCheckbox = screen.getByRole('checkbox', { name: /Voice Reply \(TTS\)/i });
    expect(webCheckbox).not.toBeDisabled();
    expect(ttsCheckbox).not.toBeDisabled();

    await user.click(webCheckbox);
    await user.type(screen.getByLabelText('Ask Mockstra AI'), 'Latest RBI repo rate guidelines');
    await user.click(screen.getByRole('button', { name: 'Send message' }));

    await waitFor(() =>
      expect(sendChatSpy).toHaveBeenCalledWith(
        expect.objectContaining({
          message: 'Latest RBI repo rate guidelines',
          useWebSearch: true,
        }),
        expect.any(AbortSignal)
      )
    );

    const webLink = await screen.findByRole('link', { name: /RBI Official Monetary Policy/i });
    expect(webLink).toHaveAttribute(
      'href',
      'https://www.rbi.org.in/scripts/bs_viewcontent.aspx?Id=1234'
    );
    expect(webLink).toHaveAttribute('target', '_blank');
    expect(webLink).toHaveAttribute('rel', 'noopener noreferrer');
    expect(screen.getByText('(www.rbi.org.in)')).toBeInTheDocument();

    // Unsafe URL never becomes an anchor link
    expect(screen.getByText('Unsafe Script Source')).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: /Unsafe Script Source/i })).not.toBeInTheDocument();

    // RAG citation retains filename • Page N format
    expect(screen.getByText(/Mockstra_Policy\.md • Page 1/i)).toBeInTheDocument();

    // Audio player sets crossOrigin + preload and renders clean fallback notice on load error
    const audioEl = container.querySelector('audio') as HTMLAudioElement;
    expect(audioEl).toBeTruthy();
    expect(audioEl).toHaveAttribute('crossorigin', 'use-credentials');
    expect(audioEl).toHaveAttribute('preload', 'metadata');
    fireEvent.error(audioEl);
    expect(await screen.findByText('Audio playback unavailable')).toBeInTheDocument();
  }, 15000);

  it('retains typed prompt and renders error banner when web search chat fails', async () => {
    const user = userEvent.setup();
    vi.spyOn(aiService, 'getStatus').mockResolvedValue({
      llmConfigured: true,
      llmProvider: 'gemini',
      sttConfigured: false,
      ttsConfigured: false,
      webSearchConfigured: true,
      embeddingConfigured: false,
      embeddingMode: 'keyword_fts5_only',
      fts5KeywordSearchAvailable: true,
      ocrAvailable: false,
      ocrEngine: 'unavailable',
    });
    vi.spyOn(aiService, 'getRagSyncStatus').mockResolvedValue({
      counts: { pending: 0, running: 0, completed: 0, failed: 0 },
      targetEmbeddingModel: 'local-hashed-bow-128',
      staleChunks: 0,
      totalChunks: 0,
      needsReindex: false,
      jobs: [],
    });
    vi.spyOn(aiService, 'sendChat').mockRejectedValueOnce(
      new ApiRequestError(
        {
          code: 'WEB_SEARCH_RATE_LIMITED',
          message: 'Tavily search rate limit exceeded. Please try again shortly.',
        },
        429
      )
    );

    renderAiPage();
    const webCheckbox = await screen.findByRole('checkbox', { name: /Web Search/i });
    await user.click(webCheckbox);
    const input = screen.getByLabelText('Ask Mockstra AI');
    await user.type(input, 'Check live forex regulations');
    await user.click(screen.getByRole('button', { name: 'Send message' }));

    expect(
      await screen.findByText('Tavily search rate limit exceeded. Please try again shortly.')
    ).toBeInTheDocument();
    expect(input).toHaveValue('Check live forex regulations');
  }, 15000);

  it('shows Connected & Verified badge, Video upload when videoSupported is true, and renders inline image/video previews', async () => {
    const user = userEvent.setup();
    vi.spyOn(aiService, 'getStatus').mockResolvedValue({
      llmConfigured: true,
      llmVerified: true,
      llmError: null,
      llmProvider: 'gemini',
      llmModel: 'gemini-3.1-flash-lite-preview',
      sttConfigured: false,
      ttsConfigured: true,
      ttsVerified: true,
      webSearchConfigured: true,
      embeddingConfigured: true,
      embeddingMode: 'semantic_remote',
      fts5KeywordSearchAvailable: true,
      visionSupported: true,
      videoSupported: true,
      ocrAvailable: false,
      ocrEngine: 'unavailable',
    });
    vi.spyOn(aiService, 'getRagSyncStatus').mockResolvedValue({
      counts: { pending: 0, running: 0, completed: 1, failed: 0 },
      targetEmbeddingModel: 'gemini:gemini-embedding-001',
      staleChunks: 0,
      totalChunks: 1,
      needsReindex: false,
      jobs: [],
    });
    vi.spyOn(aiService, 'uploadDocument').mockResolvedValueOnce({
      documentId: 701,
      filename: 'demo_clip.mp4',
      mimeType: 'video/mp4',
      byteSize: 4096,
      docKind: 'video',
      ingestionStatus: 'processed',
      contentUrl: '/api/ai/documents/701/content',
    });

    const { container } = renderAiPage();

    expect(
      await screen.findByText('Connected & Verified (gemini)', {}, { timeout: 8000 })
    ).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Video' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Image' })).toBeInTheDocument();

    const videoInput = container.querySelector(
      'input[accept="video/mp4,video/webm,video/quicktime,.mp4,.webm,.mov"]'
    ) as HTMLInputElement;
    const videoFile = new File(['\x00\x00\x00\x18ftypisom'], 'demo_clip.mp4', {
      type: 'video/mp4',
    });
    await user.upload(videoInput, videoFile);

    await waitFor(() => {
      const videoEl = container.querySelector('video') as HTMLVideoElement | null;
      expect(videoEl).toBeTruthy();
      expect(videoEl).toHaveAttribute('controls');
      expect(videoEl?.getAttribute('src')).toContain('/api/ai/documents/701/content');
    });
  }, 15000);

  it('displays honest health check warning when llmVerified is false and hides Video upload when unsupported', async () => {
    vi.spyOn(aiService, 'getStatus').mockResolvedValue({
      llmConfigured: true,
      llmVerified: false,
      llmError: 'Gemini model/key check failed (HTTP 403).',
      llmProvider: 'gemini',
      sttConfigured: false,
      ttsConfigured: false,
      webSearchConfigured: false,
      embeddingConfigured: false,
      embeddingMode: 'keyword_fts5_only',
      fts5KeywordSearchAvailable: true,
      visionSupported: true,
      videoSupported: false,
      ocrAvailable: false,
      ocrEngine: 'unavailable',
    });
    vi.spyOn(aiService, 'getRagSyncStatus').mockResolvedValue({
      counts: { pending: 0, running: 0, completed: 0, failed: 0 },
      targetEmbeddingModel: 'local-hashed-bow-128',
      staleChunks: 0,
      totalChunks: 0,
      needsReindex: false,
      jobs: [],
    });

    renderAiPage();

    expect(
      await screen.findByText('Provider Check Failed (gemini)', {}, { timeout: 8000 })
    ).toBeInTheDocument();
    expect(screen.getByText('LLM Provider Health Check Failed')).toBeInTheDocument();
    expect(screen.getByText('Gemini model/key check failed (HTTP 403).')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Video' })).not.toBeInTheDocument();
  }, 15000);

  it('supports cancelling an in-flight AI chat request via AbortController', async () => {
    const user = userEvent.setup();
    vi.spyOn(aiService, 'getStatus').mockResolvedValue({
      llmConfigured: true,
      llmVerified: true,
      llmProvider: 'gemini',
      sttConfigured: false,
      ttsConfigured: false,
      webSearchConfigured: false,
      visionSupported: true,
      videoSupported: true,
    });
    vi.spyOn(aiService, 'getRagSyncStatus').mockResolvedValue({
      counts: { pending: 0, running: 0, completed: 0, failed: 0 },
      targetEmbeddingModel: 'local-hashed-bow-128',
      staleChunks: 0,
      totalChunks: 0,
      needsReindex: false,
      jobs: [],
    });

    vi.spyOn(aiService, 'sendChat').mockImplementationOnce(
      (_payload, signal) =>
        new Promise((_resolve, reject) => {
          signal?.addEventListener('abort', () => {
            reject(new ApiRequestError({ code: 'NETWORK_ERROR', message: 'Aborted' }, 0));
          });
        })
    );

    renderAiPage();
    await screen.findByText('Connected & Verified (gemini)');
    const input = screen.getByLabelText('Ask Mockstra AI');
    await user.type(input, 'Long multimodal question');
    await user.click(screen.getByRole('button', { name: 'Send message' }));

    const cancelBtn = await screen.findByRole('button', { name: 'Cancel AI request' });
    await user.click(cancelBtn);

    expect(await screen.findByText('AI request cancelled.')).toBeInTheDocument();
    expect(input).toHaveValue('Long multimodal question');
  }, 15000);

  it('renders live DB1 account record indicator without Blueprint/RAG page citations', async () => {
    const user = userEvent.setup();
    vi.spyOn(aiService, 'getStatus').mockResolvedValue({
      llmConfigured: true,
      llmVerified: true,
      llmProvider: 'gemini',
      sttConfigured: false,
      ttsConfigured: false,
      webSearchConfigured: false,
      visionSupported: true,
      videoSupported: true,
    });
    vi.spyOn(aiService, 'getRagSyncStatus').mockResolvedValue({
      counts: { pending: 0, running: 0, completed: 0, failed: 0 },
      targetEmbeddingModel: 'gemini:gemini-embedding-001',
      staleChunks: 0,
      totalChunks: 0,
      needsReindex: false,
      jobs: [],
    });
    const assistantMsg = {
      id: 2,
      conversationId: 202,
      role: 'assistant' as const,
      contentText: 'Your verified live account balance for ••••0001 is ₹55,000.00.',
      attachments: [],
      sourceReferences: [
        {
          documentId: null,
          filename: 'Live DB1 Account Record (••••0001)',
          pageNumber: null,
          excerpt: 'Verified live balance ₹55,000.00 from authorized DB1 account record ••••0001.',
          sourceType: 'live_account_record' as const,
        },
      ],
      audioUrl: null,
      audioDurationSec: null,
      modelProvider: 'gemini',
      modelName: 'gemini-3.1-flash-lite-preview',
      createdAt: '2026-12-26T10:00:01.000Z',
    };
    const userMsg = {
      id: 1,
      conversationId: 202,
      role: 'user' as const,
      contentText: 'What is my account balance?',
      attachments: [],
      sourceReferences: [],
      audioUrl: null,
      audioDurationSec: null,
      modelProvider: null,
      modelName: null,
      createdAt: '2026-12-26T10:00:00.000Z',
    };
    vi.spyOn(aiService, 'sendChat').mockResolvedValueOnce({
      conversationId: 202,
      providerStatus: 'configured',
      userMessage: userMsg,
      assistantMessage: assistantMsg,
    });
    vi.spyOn(aiService, 'getConversation').mockResolvedValueOnce({
      id: 202,
      title: 'What is my account balance?',
      createdAt: '2026-12-26T10:00:00.000Z',
      updatedAt: '2026-12-26T10:00:01.000Z',
      messages: [userMsg, assistantMsg],
    });

    renderAiPage();
    await screen.findByText('Connected & Verified (gemini)');
    await user.type(screen.getByLabelText('Ask Mockstra AI'), 'What is my account balance?');
    await user.click(screen.getByRole('button', { name: 'Send message' }));

    expect(
      await screen.findByText('Live DB1 Account Record (••••0001)')
    ).toBeInTheDocument();
    expect(screen.queryByText(/Page/i)).not.toBeInTheDocument();
  }, 15000);
});
