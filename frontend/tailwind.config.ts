import type { Config } from "tailwindcss";

const config: Config = {
  content: [
    "./src/pages/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/components/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/app/**/*.{js,ts,jsx,tsx,mdx}",
  ],
  theme: {
    extend: {
      colors: {
        porcelain: "#FAF9F6",
        stonewash: "#F3F1EC",
        hairline: "#E6E3DA",
        ink: {
          primary: "#262D31",
          secondary: "#5E686F",
          muted: "#8B949B",
        },
        celadon: {
          DEFAULT: "#44665C",
          hover: "#36534A",
          wash: "#ECF2EF",
          ring: "#B7CCC4",
        },
        slatepill: "#5A6D82",
      },
      fontFamily: {
        sans: [
          '"PingFang SC"',
          '"Hiragino Sans GB"',
          '"Noto Sans SC"',
          '"Microsoft YaHei"',
          "system-ui",
          "sans-serif",
        ],
        mono: [
          "ui-monospace",
          "SFMono-Regular",
          "Menlo",
          "Monaco",
          "Consolas",
          "monospace",
        ],
      },
      boxShadow: {
        card: "0 1px 3px rgba(38, 45, 49, 0.04)",
        lift: "0 4px 14px rgba(38, 45, 49, 0.05)",
      },
    },
  },
  plugins: [],
};

export default config;
