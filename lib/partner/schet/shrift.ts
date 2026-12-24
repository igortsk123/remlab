// Шрифт счёта (Z120): Liberation Sans (метрики Arial — как в счетах 1С), обычный и жирный, урезан до латиницы, кириллицы и знаков счёта (№ « » — …; знака ₽ в Liberation нет — в счёте «руб.»).
// Файлы — рядом, в `shrift/*.ttf` (не строкой в коде: base64 в .ts ловил conveyor_ids как ID туров). Читаются с диска по пути от корня
// приложения (`process.cwd()`; в контейнере standalone — /app). В сборку их кладёт `outputFileTracingIncludes` в next.config.mjs
// (тест `partner-schet` сверяет путь). Пересборка файлов:
//   pyftsubset /usr/share/fonts/truetype/liberation/LiberationSans-{Regular,Bold}.ttf --no-hinting --layout-features=kern --name-IDs=* \
//     --unicodes=U+0020-007E,U+00A0,U+00AB,U+00B0,U+00BB,U+00D7,U+0401,U+0410-044F,U+0451,U+2013,U+2014,U+2019,U+201C-201E,U+2026,U+20BD,U+2116 \
//     --output-file=lib/partner/schet/shrift/LiberationSans-{Regular,Bold}-schet.ttf
// Набор знаков сверяет тест tests/unit/partner-schet.test.ts.

import { readFileSync } from "node:fs";
import path from "node:path";

/** Папка шрифтов от корня приложения — та же строка, что в next.config.mjs (`outputFileTracingIncludes`). */
export const SHRIFT_PAPKA = "lib/partner/schet/shrift";

let kesh: { obych: Buffer; zhir: Buffer } | null = null;

/** Байты шрифтов счёта (читаются один раз). Нет файла — исключение с путём: значит, сборка его не положила. */
export function shriftyFajly(): { obych: Buffer; zhir: Buffer } {
  if (!kesh) {
    kesh = {
      obych: readFileSync(path.join(process.cwd(), "lib/partner/schet/shrift/LiberationSans-Regular-schet.ttf")),
      zhir: readFileSync(path.join(process.cwd(), "lib/partner/schet/shrift/LiberationSans-Bold-schet.ttf")),
    };
  }
  return kesh;
}
