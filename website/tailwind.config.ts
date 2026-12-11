import type { Config } from "tailwindcss";

const config: Config = {
  darkMode: "class",
  content: [
    "./src/pages/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/components/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/app/**/*.{js,ts,jsx,tsx,mdx}",
  ],
  theme: {
    extend: {
      colors: {
        navy: {
          950: "rgb(var(--sg-navy-950) / <alpha-value>)",
          900: "rgb(var(--sg-navy-900) / <alpha-value>)",
          850: "rgb(var(--sg-navy-850) / <alpha-value>)",
          800: "rgb(var(--sg-navy-800) / <alpha-value>)",
          700: "rgb(var(--sg-navy-700) / <alpha-value>)",
        },
        electric: {
          400: "#60A5FA",
          500: "#3B82F6",
          600: "#2563EB",
        },
        cyanbrand: {
          400: "#22D3EE",
          500: "#06B6D4",
          600: "#0891B2",
        },
      },
    },
  },
  plugins: [],
};

export default config;
