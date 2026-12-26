import { useCallback, useState } from 'react';

function makeKey(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID();
  }
  return `mkey-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}

export function useIdempotencyKey() {
  const [idempotencyKey, setIdempotencyKey] = useState<string>(makeKey);

  const rotateKey = useCallback(() => {
    setIdempotencyKey(makeKey());
  }, []);

  return { idempotencyKey, rotateKey };
}
