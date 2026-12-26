/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,ts,jsx,tsx}'],
  theme: {
    extend: {
      colors: {
        canvas: '#FAF7F2',
        surface: '#FFFFFF',
        ink: {
          DEFAULT: '#1F1B16',
          muted: '#5E564C',
          subtle: '#7B7266',
        },
        line: '#E6DFD3',
        brand: {
          50: '#FFF4ED',
          100: '#FFE4D1',
          500: '#E85D04',
          600: '#CC4F02',
          700: '#A53F02',
        },
      },
      fontFamily: {
        sans: [
          'ui-sans-serif',
          'system-ui',
          '-apple-system',
          'BlinkMacSystemFont',
          '"Segoe UI"',
          'Roboto',
          '"Helvetica Neue"',
          'Arial',
          'sans-serif',
        ],
      },
      boxShadow: {
        card: '0 1px 2px rgba(31, 27, 22, 0.04), 0 4px 16px rgba(31, 27, 22, 0.04)',
        elevated: '0 8px 28px rgba(31, 27, 22, 0.12)',
      },
    },
  },
  plugins: [],
};
