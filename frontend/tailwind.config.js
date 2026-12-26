/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        mockstra: {
          bg: '#F4F3FA',
          'bg-alt': '#F7F8FC',
          surface: '#FFFFFF',
          purple: '#C48AF2',
          'purple-deep': '#A96AE8',
          periwinkle: '#9BB7F4',
          cyan: '#83E4D5',
          'cyan-deep': '#55CDBE',
          ink: '#172033',
          secondary: '#5A6478',
          muted: '#646E82',
          border: '#E4E7F2',
          success: '#1E7A56',
          'success-bg': '#E6F7F0',
          danger: '#C23140',
          'danger-bg': '#FDECEF',
          warning: '#8A530B',
          'warning-bg': '#FEF5E6',
        },
      },
      fontFamily: {
        sans: ['"Plus Jakarta Sans"', '"Inter"', 'system-ui', '-apple-system', 'sans-serif'],
        signature: ['"Dancing Script"', '"Caveat"', '"Segoe Script"', 'cursive'],
      },
      borderRadius: {
        card: '1.25rem',
        logo: '1.75rem',
      },
      boxShadow: {
        card: '0 10px 30px rgba(74, 63, 115, 0.07), 0 2px 6px rgba(23, 32, 51, 0.04)',
        'card-hover': '0 14px 36px rgba(132, 112, 200, 0.14), 0 4px 10px rgba(23, 32, 51, 0.05)',
        glow: '0 8px 24px rgba(169, 106, 232, 0.22), 0 4px 14px rgba(118, 222, 208, 0.20)',
        soft: '0 4px 14px rgba(23, 32, 51, 0.06)',
        pill: '0 6px 18px rgba(155, 183, 244, 0.22)',
      },
      backgroundImage: {
        'mockstra-gradient': 'linear-gradient(135deg, #C48AF2 0%, #9BB7F4 48%, #83E4D5 100%)',
        'mockstra-gradient-h': 'linear-gradient(90deg, #C084F5 0%, #9BBBF5 50%, #86E5D7 100%)',
        'mockstra-gradient-soft':
          'linear-gradient(135deg, rgba(196,138,242,0.16) 0%, rgba(155,183,244,0.14) 50%, rgba(131,228,213,0.16) 100%)',
        'mockstra-card-gradient': 'linear-gradient(135deg, #BE8BF2 0%, #99B5F4 52%, #8CE3D6 100%)',
      },
      keyframes: {
        shimmer: {
          '0%': { backgroundPosition: '-200% 0' },
          '100%': { backgroundPosition: '200% 0' },
        },
        fadeIn: {
          '0%': { opacity: '0', transform: 'translateY(4px)' },
          '100%': { opacity: '1', transform: 'translateY(0)' },
        },
      },
      animation: {
        shimmer: 'shimmer 1.6s linear infinite',
        'fade-in': 'fadeIn 0.22s ease-out',
      },
    },
  },
  plugins: [],
};
