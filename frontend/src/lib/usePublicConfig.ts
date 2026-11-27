"use client";

import { useEffect, useState } from "react";
import { fetchPublicConfig } from "./api";
import type { AuthMode } from "./types";

/** Identity-free deployment mode; null until loaded or when the probe fails. */
export function usePublicConfig(): AuthMode | null {
  const [authMode, setAuthMode] = useState<AuthMode | null>(null);

  useEffect(() => {
    let active = true;
    fetchPublicConfig()
      .then((config) => {
        if (active) {
          setAuthMode(config.auth_mode);
        }
      })
      .catch(() => {
        // EXIT: Config is advisory; customer flows stay usable without it.
      });
    return () => {
      active = false;
    };
  }, []);

  return authMode;
}
