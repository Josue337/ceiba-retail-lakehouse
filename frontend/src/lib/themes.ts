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
    background: "#FCFCFC",
    panel: "#F3F4F5",
    text: "#5C6166",
    heading: "#41464B",
    border: "#DFE1E4",
    accent: "#C76D16",
    blue: "#0075B8",
    green: "#648900",
    purple: "#9564BD",
    red: "#C93C47",
  },
};

export type Theme = keyof typeof themes;
export type ThemeColors = (typeof themes)[Theme];
