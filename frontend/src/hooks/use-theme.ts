"use client";

import { useSyncExternalStore } from "react";
import { themes, type Theme } from "@/lib/themes";

function subscribe(callback: () => void) {
  window.addEventListener("storage", callback);
  window.addEventListener("ayu-theme", callback);

  return () => {
    window.removeEventListener("storage", callback);
    window.removeEventListener("ayu-theme", callback);
  };
}

function getTheme(): Theme {
  const saved = localStorage.getItem("ceiba-theme");

  if (saved === "dark" || saved === "light") {
    return saved;
  }

  return "light";
}

function getServerTheme(): Theme {
  return "light";
}

export function useTheme() {
  const theme = useSyncExternalStore(
    subscribe,
    getTheme,
    getServerTheme
  );

  function toggleTheme() {
    localStorage.setItem(
      "ceiba-theme",
      theme === "dark" ? "light" : "dark"
    );

    window.dispatchEvent(new Event("ayu-theme"));
  }

  return {
    theme,
    colors: themes[theme],
    toggleTheme,
  };
}
