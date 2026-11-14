const v = (name) => `rgb(var(--${name}) / <alpha-value>)`
/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  darkMode: ['class', '[data-theme="dark"]'],
  theme: {
    extend: {
      colors: {
        bg: v('bg'), surface: v('surface'), sunken: v('sunken'), ink: v('ink'), muted: v('muted'), faint: v('faint'),
        line: v('line'), strong: v('line-strong'), accent: v('accent'), 'accent-soft': v('accent-soft'),
        flag: v('flag'), amber: v('amber'),
        sev: { critical: v('sev-critical'), high: v('sev-high'), medium: v('sev-medium'), low: v('sev-low'), info: v('sev-info') },
      },
      fontFamily: {
        sans: ['"IBM Plex Sans"', 'system-ui', 'sans-serif'],
        serif: ['"Source Serif 4 Variable"', 'Georgia', 'serif'],
      },
      fontSize: { '2xs': ['11px', '15px'], xs: ['12px', '16px'], sm: ['13px', '18px'], base: ['14px', '21px'] },
      borderRadius: { DEFAULT: '4px', md: '5px', lg: '6px' },
    },
  },
  plugins: [({ addVariant }) => addVariant('pointer-coarse', '@media (pointer: coarse)')],
}
