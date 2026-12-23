import {
  CoverIcon,
  HwpImageIcon,
  HwpMergeIcon,
  ImageConvertIcon,
  PdfCompressIcon,
  PdfConvertIcon,
  TocCheckIcon,
} from "../components/AppIcons";
import PdfCompressor from "../pages/PdfCompressor";
import ImageConverter from "../pages/ImageConverter";
import HwpImageConverter from "../pages/HwpImageConverter";
import HwpMerger from "../pages/HwpMerger";
import CoverMaker from "../pages/CoverMaker";
import HwpToPdf from "../pages/HwpToPdf";
import TocCheck from "../pages/TocCheck";
import type { UtilityModule } from "./types";

/**
 * The portal's utility registry — the single source of truth for navigation and
 * routing. App.tsx derives the sidebar and <Routes> entirely from this array.
 * The array order is the sidebar order.
 *
 * ▶ To add a new utility:
 *   1. Create a page component under src/pages/<Name>.tsx
 *   2. (Optional) add a matching API module under api-modules/ (see registry there)
 *   3. Append ONE entry below.
 * See docs/유틸리티_추가_가이드.md for the full checklist.
 */
export const modules: UtilityModule[] = [
  {
    id: "hwp-image-converter",
    path: "/",
    label: "삽입그림 정리",
    icon: HwpImageIcon,
    accent: "emerald",
    Component: HwpImageConverter,
  },
  {
    id: "hwp-merger",
    path: "/merge",
    label: "한글 합본",
    icon: HwpMergeIcon,
    accent: "blue",
    Component: HwpMerger,
  },
  {
    id: "cover-maker",
    path: "/cover",
    label: "표지 제작",
    icon: CoverIcon,
    accent: "yellow",
    Component: CoverMaker,
  },
  {
    id: "hwp-pdf",
    path: "/pdf-convert",
    label: "PDF 변환",
    icon: PdfConvertIcon,
    accent: "rose",
    Component: HwpToPdf,
  },
  {
    id: "toc-check",
    path: "/toc-check",
    label: "목차 검토",
    icon: TocCheckIcon,
    accent: "cyan",
    Component: TocCheck,
  },
  {
    id: "pdf-compressor",
    path: "/pdf",
    label: "PDF 압축",
    icon: PdfCompressIcon,
    accent: "orange",
    Component: PdfCompressor,
  },
  {
    id: "image-converter",
    path: "/image",
    label: "이미지 변환",
    icon: ImageConvertIcon,
    accent: "purple",
    Component: ImageConverter,
  },
];
