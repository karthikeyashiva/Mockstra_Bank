import { useCallback, useEffect, useRef, useState } from 'react';
import { aiService } from '@/services/aiService';

const PREFERRED_RECORDING_MIMES = [
  'audio/webm;codecs=opus',
  'audio/webm',
  'audio/ogg;codecs=opus',
  'audio/ogg',
  'audio/mp4',
];

function resolveExtensionForMime(mimeType: string): string {
  const base = mimeType.split(';', 1)[0].trim().toLowerCase();
  if (base === 'audio/mp4' || base === 'video/mp4') return 'm4a';
  if (base === 'audio/ogg' || base === 'application/ogg' || base === 'audio/oga') return 'ogg';
  if (base === 'audio/wav' || base === 'audio/x-wav' || base === 'audio/wave') return 'wav';
  if (base === 'audio/mpeg' || base === 'audio/mp3') return 'mp3';
  return 'webm';
}

export function useVoiceIO(onTranscript: (text: string) => void) {
  const [recording, setRecording] = useState(false);
  const [transcribing, setTranscribing] = useState(false);
  const [voiceError, setVoiceError] = useState<string | null>(null);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const streamRef = useRef<MediaStream | null>(null);
  const startingRef = useRef(false);
  const mountedRef = useRef(true);

  const stopTracks = useCallback(() => {
    streamRef.current?.getTracks().forEach((t) => t.stop());
    streamRef.current = null;
  }, []);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      if (recorderRef.current && recorderRef.current.state !== 'inactive') {
        try {
          recorderRef.current.onstop = null;
          recorderRef.current.onerror = null;
          recorderRef.current.stop();
        } catch {
          // ignore unmount cleanup error
        }
      }
      stopTracks();
    };
  }, [stopTracks]);

  const startRecording = useCallback(async () => {
    if (startingRef.current || recording || transcribing) return;
    setVoiceError(null);
    if (
      typeof navigator === 'undefined' ||
      !navigator.mediaDevices?.getUserMedia ||
      typeof MediaRecorder === 'undefined'
    ) {
      setVoiceError('Microphone recording is not supported in this browser.');
      return;
    }

    startingRef.current = true;
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      if (!mountedRef.current) {
        stream.getTracks().forEach((t) => t.stop());
        return;
      }
      streamRef.current = stream;
      chunksRef.current = [];

      const supportedMime =
        typeof MediaRecorder.isTypeSupported === 'function'
          ? PREFERRED_RECORDING_MIMES.find((mime) => MediaRecorder.isTypeSupported(mime))
          : undefined;
      const recorder = supportedMime
        ? new MediaRecorder(stream, { mimeType: supportedMime })
        : new MediaRecorder(stream);

      recorder.ondataavailable = (ev) => {
        if (ev.data.size > 0) chunksRef.current.push(ev.data);
      };
      recorder.onerror = () => {
        stopTracks();
        chunksRef.current = [];
        if (mountedRef.current) {
          setRecording(false);
          setVoiceError('Microphone recording encountered an audio capture error.');
        }
      };
      recorder.onstop = async () => {
        stopTracks();
        if (!mountedRef.current) return;
        const resolvedMime = recorder.mimeType || supportedMime || 'audio/webm';
        const blob = new Blob(chunksRef.current, { type: resolvedMime });
        chunksRef.current = [];
        if (blob.size === 0) {
          setVoiceError('No audio was captured.');
          return;
        }
        const filename = `voice-query.${resolveExtensionForMime(resolvedMime)}`;
        setTranscribing(true);
        try {
          const text = await aiService.transcribeAudio(blob, filename);
          if (mountedRef.current) onTranscript(text);
        } catch (err) {
          if (mountedRef.current) {
            setVoiceError(
              err instanceof Error ? err.message : 'Speech transcription is unavailable.'
            );
          }
        } finally {
          if (mountedRef.current) setTranscribing(false);
        }
      };
      recorderRef.current = recorder;
      recorder.start();
      setRecording(true);
    } catch {
      stopTracks();
      if (mountedRef.current) {
        setVoiceError('Microphone permission denied or no audio device found.');
      }
    } finally {
      startingRef.current = false;
    }
  }, [onTranscript, recording, stopTracks, transcribing]);

  const stopRecording = useCallback(() => {
    if (recorderRef.current && recorderRef.current.state !== 'inactive') {
      recorderRef.current.stop();
    }
    setRecording(false);
  }, []);

  return {
    recording,
    transcribing,
    voiceError,
    clearVoiceError: () => setVoiceError(null),
    startRecording,
    stopRecording,
  };
}
