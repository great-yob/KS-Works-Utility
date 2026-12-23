import type { ComponentType } from "react";

/**
 * Module colours — one per module, each clearly apart from the others (docs/modules/theme.md "Module colours").
 * Each name has a [data-accent="…"] block in src/index.css; add a block there before adding a name here.
 */
export type AccentColor = "emerald" | "blue" | "yellow" | "rose" | "cyan" | "orange" | "purple";

/**
 * A single utility in the portal. One module === one sidebar entry + one route.
 * This is the contract every utility must satisfy to plug into the portal.
 */
export interface UtilityModule {
  /** Unique, kebab-case id. Used as the React key. */
  id: string;
  /** Router path. Exactly one module must use "/" (the landing utility). */
  path: string;
  /** Sidebar label (Korean UI). */
  label: string;
  /** Sidebar icon (src/components/AppIcons.tsx — colour SVGs in the KS-Office mini-app style). */
  icon: ComponentType<{ className?: string }>;
  /** Module colour: sidebar, dock, page (every `mod-*` class) and log. */
  accent: AccentColor;
  /** The page component rendered at `path`. */
  Component: ComponentType;
}
