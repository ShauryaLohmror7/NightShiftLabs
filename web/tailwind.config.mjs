/** @type {import('tailwindcss').Config} */
const config = {
  content: ["./app/**/*.{ts,tsx}", "./src/**/*.{ts,tsx}"],
  corePlugins: { preflight: false },
  theme: {
    extend: {
      colors: {
        paper: "var(--paper)", ink: "var(--ink)", deep: "var(--deep)",
        teal: "var(--teal)", mint: "var(--mint)", accent: "var(--accent)", rule: "var(--rule)",
      },
      fontFamily: { sans: ["var(--font-sans)"], mono: ["var(--font-mono)"] },
    },
  },
}

export default config
