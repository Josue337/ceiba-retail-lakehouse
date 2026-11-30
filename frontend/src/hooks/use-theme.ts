"use client";

import { useSyncExternalStore } from "react";
import { themes, type Theme } from "@/lib/themes";

function subscribe(callback: () => void) {
  window.addEventListener("storage", callback);
  window.addEventListener("ayu-theme", callback);

  const media = window.matchMedia(
    "(prefers-color-scheme: dark)"
  );

  media.addEventListener("change", callback);

  return () => {
    window.removeEventListener("storage", callback);
    window.removeEventListener("ayu-theme", callback);
    media.removeEventListener("change", callback);
  };
}

function getTheme(): Theme {
  const saved = localStorage.getItem("ceiba-theme");

  if (saved === "dark" || saved === "light") {
    return saved;
  }

  return window.matchMedia(
    "(prefers-color-scheme: dark)"
  ).matches
    ? "dark"
    : "light";
}

function getServerTheme(): Theme {
  return "dark";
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
