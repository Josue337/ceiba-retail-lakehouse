export const themes = {
  dark: {
    background: "#0B0E14",
    panel: "#0F131A",
    text: "#BFBDB6",
    heading: "#E6E1CF",
    border: "#242B38",
    accent: "#E6B450",
    blue: "#59C2FF",
    green: "#AAD94C",
    purple: "#D2A6FF",
    red: "#F07178",
  },
  light: {
    background: "#f0f3f7",
    panel: "#ffffff",
    text: "#43546b",
    heading: "#14243c",
    border: "#d7dfe9",
    accent: "#14548b",
    blue: "#2775b8",
    green: "#16756a",
    purple: "#7352a1",
    red: "#b23a48",
  },
};

export type Theme = keyof typeof themes;
export type ThemeColors = (typeof themes)[Theme];
