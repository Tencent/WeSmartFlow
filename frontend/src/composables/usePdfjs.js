/**
 * 按需懒加载 pdfjs-dist（~1.5 MB），仅在用户实际打开 PDF 课件/文档时拉取，
 * 并统一指向本地托管的 /pdfjs/cmaps/ 避免依赖外网 unpkg CDN。
 */

export const PDFJS_CMAP_URL = "/pdfjs/cmaps/";

let pdfjsPromise = null;

export function loadPdfjs() {
  if (!pdfjsPromise) {
    pdfjsPromise = import("pdfjs-dist/webpack.mjs").then((lib) => {
      lib.GlobalWorkerOptions.fontFamily =
        "'PingFang SC', 'Noto Sans CJK SC', 'Source Han Sans SC', 'FandolSong-Regular', 'Droid Sans Fallback', 'SimSun', 'Microsoft YaHei', sans-serif";
      lib.GlobalWorkerOptions.useSystemFonts = true;
      lib.GlobalWorkerOptions.cMapUrl = PDFJS_CMAP_URL;
      lib.GlobalWorkerOptions.cMapPacked = true;
      return lib;
    });
  }
  return pdfjsPromise;
}
