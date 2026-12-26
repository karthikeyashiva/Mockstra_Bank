/**
 * Mockstra Bank Design Tokens — derived directly from the 18-page reference PDF.
 */

export const MOCKSTRA_THEME = {
  brand: {
    name: 'Mockstra',
    bankName: 'Mockstra Bank',
    tagline: 'Your Digital Banking Experience',
    founderLabel: 'Founder & Administered by',
    founderName: 'Karthikeyashivaputtha',
    simulationNote: 'Mockstra Simulation — Not an actual RBI-regulated bank or payment network.',
  },
  colors: {
    background: '#F4F3FA',
    backgroundAlt: '#F7F8FC',
    surface: '#FFFFFF',
    purple: '#C48AF2',
    purpleDeep: '#A96AE8',
    periwinkle: '#9BB7F4',
    cyan: '#83E4D5',
    cyanDeep: '#55CDBE',
    ink: '#172033',
    textSecondary: '#5A6478',
    textMuted: '#646E82',
    border: '#E4E7F2',
    success: '#1E7A56',
    successBg: '#E6F7F0',
    danger: '#C23140',
    dangerBg: '#FDECEF',
    warning: '#8A530B',
    warningBg: '#FEF5E6',
  },
  gradients: {
    primary: 'linear-gradient(135deg, #C48AF2 0%, #9BB7F4 48%, #83E4D5 100%)',
    horizontal: 'linear-gradient(90deg, #C084F5 0%, #9BBBF5 50%, #86E5D7 100%)',
    soft: 'linear-gradient(135deg, rgba(196,138,242,0.16) 0%, rgba(155,183,244,0.14) 50%, rgba(131,228,213,0.16) 100%)',
    card: 'linear-gradient(135deg, #BE8BF2 0%, #99B5F4 52%, #8CE3D6 100%)',
  },
} as const;

export const ALLOWED_IMAGE_MIME_TYPES = [
  'image/jpeg',
  'image/png',
  'image/webp',
] as const;

export const ALLOWED_PDF_MIME_TYPES = ['application/pdf'] as const;

export const DEFAULT_MAX_UPLOAD_BYTES = 10 * 1024 * 1024; // 10 MB configurable ceiling
