import { useEffect, useRef, useState, type PointerEvent } from 'react';
import { Eraser, Image as ImageIcon, PenTool, Save, Type } from 'lucide-react';
import type { SignatureType } from '@/types';
import { validateImageFile } from '@/utils/files';
import { Button } from '@/components/ui/Button';

export interface SignaturePadProps {
  signatureType: SignatureType;
  typedText: string;
  imagePreviewUrl: string | null;
  onTypeChange: (mode: SignatureType) => void;
  onTypedTextChange: (text: string) => void;
  onImageSave: (dataUrl: string, name?: string) => void;
  onClear: () => void;
  disabled?: boolean;
  error?: string;
}

/**
 * Multi-mode Signature widget matching PDF pages 4–6:
 *   1. Type (handwritten cursive live preview)
 *   2. Draw (mouse / touch / stylus canvas w/ Clear & Save)
 *   3. Upload Image (JPG/JPEG/PNG/WebP, original clarity)
 */
export function SignaturePad({
  signatureType,
  typedText,
  imagePreviewUrl,
  onTypeChange,
  onTypedTextChange,
  onImageSave,
  onClear,
  disabled = false,
  error,
}: SignaturePadProps) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const uploadRef = useRef<HTMLInputElement>(null);
  const [drawing, setDrawing] = useState(false);
  const [hasStroke, setHasStroke] = useState(false);
  const [localError, setLocalError] = useState<string | null>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas || signatureType !== 'draw') return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    ctx.strokeStyle = '#172033';
    ctx.lineWidth = 2.4;
    ctx.lineCap = 'round';
    ctx.lineJoin = 'round';
  }, [signatureType]);

  const getCoords = (e: PointerEvent<HTMLCanvasElement>) => {
    const rect = e.currentTarget.getBoundingClientRect();
    const scaleX = e.currentTarget.width / (rect.width || 1);
    const scaleY = e.currentTarget.height / (rect.height || 1);
    return {
      x: (e.clientX - rect.left) * scaleX,
      y: (e.clientY - rect.top) * scaleY,
    };
  };

  const startDraw = (e: PointerEvent<HTMLCanvasElement>) => {
    if (disabled) return;
    const ctx = canvasRef.current?.getContext('2d');
    if (!ctx) return;
    e.currentTarget.setPointerCapture?.(e.pointerId);
    const { x, y } = getCoords(e);
    ctx.beginPath();
    ctx.moveTo(x, y);
    setDrawing(true);
    setHasStroke(true);
  };

  const moveDraw = (e: PointerEvent<HTMLCanvasElement>) => {
    if (!drawing || disabled) return;
    const ctx = canvasRef.current?.getContext('2d');
    if (!ctx) return;
    const { x, y } = getCoords(e);
    ctx.lineTo(x, y);
    ctx.stroke();
  };

  const endDraw = () => {
    setDrawing(false);
  };

  const clearCanvas = () => {
    const canvas = canvasRef.current;
    const ctx = canvas?.getContext('2d');
    if (canvas && ctx) {
      ctx.clearRect(0, 0, canvas.width, canvas.height);
    }
    setHasStroke(false);
    onClear();
  };

  const saveCanvas = () => {
    const canvas = canvasRef.current;
    if (!canvas || !hasStroke) {
      setLocalError('Please draw your signature before saving.');
      return;
    }
    setLocalError(null);
    onImageSave(canvas.toDataURL('image/png'), 'drawn-signature.png');
  };

  const handleUpload = (file?: File) => {
    if (!file) return;
    const check = validateImageFile(file);
    if (!check.valid) {
      setLocalError(check.error ?? 'Invalid signature image.');
      return;
    }
    setLocalError(null);
    const reader = new FileReader();
    reader.onload = () => {
      if (typeof reader.result === 'string') {
        onImageSave(reader.result, file.name);
      }
    };
    reader.readAsDataURL(file);
  };

  const modeButtons: Array<{ mode: SignatureType; label: string; icon: typeof Type }> = [
    { mode: 'type', label: 'Type', icon: Type },
    { mode: 'draw', label: 'Draw', icon: PenTool },
    { mode: 'upload', label: 'Upload Image', icon: ImageIcon },
  ];

  return (
    <div className="grid grid-cols-1 gap-3 md:grid-cols-[160px_1fr_140px] md:items-center">
      {/* Left mode selector matching PDF row 6 */}
      <select
        aria-label="Signature mode"
        value={signatureType}
        disabled={disabled}
        onChange={(e) => {
          setLocalError(null);
          onTypeChange(e.target.value as SignatureType);
        }}
        className="h-10 rounded-xl border border-mockstra-border bg-white px-3 text-sm font-medium text-mockstra-ink focus:border-mockstra-periwinkle focus:outline-none focus:ring-2 focus:ring-mockstra-periwinkle/25 disabled:bg-mockstra-bg-alt"
      >
        <option value="type">Type Signature</option>
        <option value="draw">Draw Signature</option>
        <option value="upload">Upload Image</option>
      </select>

      {/* Center live signature preview / pad */}
      <div className="rounded-xl border border-mockstra-border bg-white p-3 shadow-soft">
        {signatureType === 'type' && (
          <div className="space-y-2">
            <input
              type="text"
              aria-label="Typed signature"
              value={typedText}
              disabled={disabled}
              placeholder="Type your signature..."
              onChange={(e) => onTypedTextChange(e.target.value)}
              className="h-9 w-full rounded-lg border border-mockstra-border px-3 text-sm text-mockstra-ink focus:border-mockstra-periwinkle focus:outline-none"
            />
            <div className="flex h-16 items-center justify-center rounded-lg border border-dashed border-mockstra-border bg-mockstra-bg-alt/60 px-3">
              <span className="font-signature text-3xl text-mockstra-ink">
                {typedText || 'Signature'}
              </span>
            </div>
          </div>
        )}

        {signatureType === 'draw' && (
          <div className="space-y-2">
            <canvas
              ref={canvasRef}
              width={440}
              height={120}
              aria-label="Signature drawing canvas"
              onPointerDown={startDraw}
              onPointerMove={moveDraw}
              onPointerUp={endDraw}
              onPointerLeave={endDraw}
              className="h-24 w-full touch-none rounded-lg border border-dashed border-mockstra-periwinkle bg-white cursor-crosshair"
            />
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="text-[11px] text-mockstra-muted">
                Draw with mouse, touch, or stylus.
              </span>
              {!disabled && (
                <div className="flex gap-2">
                  <Button variant="secondary" size="sm" leftIcon={<Eraser size={13} />} onClick={clearCanvas}>
                    Clear
                  </Button>
                  <Button variant="gradient" size="sm" leftIcon={<Save size={13} />} onClick={saveCanvas}>
                    Save
                  </Button>
                </div>
              )}
            </div>
            {imagePreviewUrl && (
              <div className="flex items-center gap-2 rounded-lg bg-mockstra-success-bg px-2.5 py-1.5 text-[11px] font-medium text-mockstra-success">
                <span>Saved preview:</span>
                <img src={imagePreviewUrl} alt="Saved drawn signature" className="h-8 max-w-[140px] object-contain" />
              </div>
            )}
          </div>
        )}

        {signatureType === 'upload' && (
          <div className="space-y-2">
            <div className="flex h-20 items-center justify-center rounded-lg border border-dashed border-mockstra-border bg-mockstra-bg-alt/60 p-2">
              {imagePreviewUrl ? (
                <img
                  src={imagePreviewUrl}
                  alt="Uploaded signature preview"
                  className="max-h-16 max-w-full object-contain"
                />
              ) : (
                <span className="text-xs text-mockstra-muted">No signature image uploaded</span>
              )}
            </div>
            {!disabled && (
              <div className="flex items-center justify-center gap-2">
                <Button variant="outlined" size="sm" leftIcon={<ImageIcon size={13} />} onClick={() => uploadRef.current?.click()}>
                  Choose Image
                </Button>
                {imagePreviewUrl && (
                  <Button variant="ghost" size="sm" onClick={onClear}>
                    Remove
                  </Button>
                )}
              </div>
            )}
            <input
              ref={uploadRef}
              type="file"
              aria-label="Upload signature image file"
              accept=".jpg,.jpeg,.png,.webp,image/jpeg,image/png,image/webp"
              className="hidden"
              onChange={(e) => {
                handleUpload(e.target.files?.[0]);
                e.target.value = '';
              }}
            />
          </div>
        )}

        {(localError || error) && (
          <p role="alert" className="mt-1.5 text-xs font-medium text-mockstra-danger">
            {localError ?? error}
          </p>
        )}
      </div>

      {/* Right stacked mode buttons matching PDF pages 4–6 */}
      <div className="flex flex-row gap-1.5 md:flex-col">
        {modeButtons.map(({ mode, label, icon: Icon }) => {
          const active = signatureType === mode;
          return (
            <button
              key={mode}
              type="button"
              disabled={disabled}
              onClick={() => {
                setLocalError(null);
                onTypeChange(mode);
              }}
              className={`inline-flex flex-1 items-center justify-center gap-1.5 rounded-full border px-3 py-1.5 text-xs font-semibold transition disabled:opacity-60 ${
                active
                  ? 'border-transparent bg-mockstra-gradient-h text-mockstra-ink shadow-soft'
                  : 'border-mockstra-border bg-white text-mockstra-ink hover:bg-mockstra-bg-alt'
              }`}
            >
              <Icon size={12} />
              <span>{label}</span>
            </button>
          );
        })}
      </div>
    </div>
  );
}
