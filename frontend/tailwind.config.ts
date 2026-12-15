import type { Config } from "tailwindcss";

const config: Config = {
  content: ["./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        surface: {
          DEFAULT: "#050811",
          raised: "#0B1120",
          overlay: "#121C33",
        },
        line: "#1E2B45",
        accent: {
          DEFAULT: "#4F46E5",
          hover: "#6366F1",
          cyan: "#38BDF8",
          soft: "rgba(99, 102, 241, 0.16)",
        },
      },
      fontFamily: {
        display: [
          "var(--font-display)",
          "var(--font-sans)",
          "system-ui",
          "-apple-system",
          "sans-serif",
        ],
        sans: [
          "var(--font-sans)",
          "system-ui",
          "-apple-system",
          "Segoe UI",
          "Roboto",
          "Helvetica Neue",
          "Arial",
          "sans-serif",
        ],
        mono: [
          "var(--font-mono)",
          "ui-monospace",
          "SFMono-Regular",
          "Menlo",
          "Consolas",
          "monospace",
        ],
      },
      boxShadow: {
        card: "0 1px 2px rgb(0 0 0 / 0.45), inset 0 1px 0 rgb(255 255 255 / 0.04)",
        overlay: "0 20px 50px rgb(2 6 23 / 0.65), inset 0 1px 0 rgb(255 255 255 / 0.06)",
        glow: "0 0 0 1px rgb(56 189 248 / 0.22), 0 10px 30px -12px rgb(79 70 229 / 0.45)",
      },
      animation: {
        "fade-in": "fade-in 0.18s ease-out",
        "slide-up": "slide-up 0.24s ease-out",
      },
      keyframes: {
        "fade-in": {
          from: { opacity: "0" },
          to: { opacity: "1" },
        },
        "slide-up": {
          from: { opacity: "0", transform: "translateY(8px)" },
          to: { opacity: "1", transform: "translateY(0)" },
        },
      },
    },
  },
  plugins: [],
};

export default config;
