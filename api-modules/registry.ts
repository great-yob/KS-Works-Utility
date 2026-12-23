import type { Express } from "express";
import type { ApiModule } from "./types";
import { hwpImageModule } from "./hwpImage";
import { hwpMergeModule } from "./hwpMerge";
import { coverModule } from "./cover";
import { hwpPdfModule } from "./hwpPdf";
import { tocCheckModule } from "./tocCheck";

/**
 * Backend counterpart to src/modules/registry.tsx. Each entry owns a slice of
 * the /api surface.
 *
 * ▶ To add a utility's backend: create a file exporting an ApiModule (copy
 *   hwpPdf.ts), then append it to this array.
 *
 * NOTE: The original /api/compress and /api/image/* endpoints still live inline
 * in server.ts for now. New utilities should be added here as modules.
 */
export const apiModules: ApiModule[] = [
  hwpImageModule,
  hwpMergeModule,
  coverModule,
  hwpPdfModule,
  tocCheckModule,
];

/** Mount every registered module on the shared Express app. */
export function registerModules(app: Express): void {
  for (const mod of apiModules) {
    mod.register(app);
    console.log(`[모듈 등록] ${mod.id}`);
  }
}
