import type { Config } from "tailwindcss";

const config: Config = {
  content: [
    "./app/**/*.{js,ts,jsx,tsx}",
    "./components/**/*.{js,ts,jsx,tsx}",
  ],
  theme: {
    extend: {
      colors: {
        ink: "#0f172a",
        fog: "#e2e8f0",
        haze: "#f8fafc",
        paper: "#fdfaf5",
        accent: "#7c3aed",
        accentMuted: "#ede9fe",
        blush: "#fce7f3",
        mint: "#dcfce7",
        inkSoft: "#1f2937",
      },
      boxShadow: {
        card: "0 10px 30px rgba(15, 23, 42, 0.10)",
      },
    },
  },
  plugins: [],
};

export default config;
