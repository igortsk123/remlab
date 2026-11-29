// Ссылка Этажей по имени загруженного файла (T-try-imya-fajla, владелец TG 2267/2268: «при загрузке файла автоматом ссылку подставлять, чтоб всё было
// натурально»). Листы нашего сбора названы `<город>-<номер>.*` (`voronezh-9786631.jpeg`) → `https://voronezh.etagi.com/realty/9786631/`.
// Форма /try вписывает её в пустое поле объявления (видно человеку, можно стереть); воркер по ссылке в тексте находит объявление в наших
// index.csv — шаблон ссылки там `tools/floorplan/etazhi/rules/s-sajta.json` (`ssylka_shablon`), сверка с ним — tests/unit/trial-imya-fajla.test.ts.

// Имя целиком: `<город>-<номер>`, копия браузера « (1)», расширение. Хвост после номера («IMG-20261129-WA0001.jpg») — не наше имя.
const NAME = /^([a-z]{2,30})-(\d{5,12})(?:\s*\(\d{1,3}\))?\.[a-z0-9]{2,5}$/i;
// Имена снимков телефонов и сканеров того же вида (`IMG-20261129.jpg`, `PXL-…`) — не город: ссылку на несуществующий город не вписываем
const CAMERA = new Set(["img", "image", "pxl", "dsc", "dscn", "dcim", "photo", "foto", "scan", "screenshot", "vid", "mvimg", "pano", "wp", "signal", "telegram", "whatsapp", "file", "doc", "plan"]);

/** Имя файла (с путём или без) → ссылка Этажей или null, если имя не `<город>-<номер>`. */
export function etagiLink(fileName: string | null | undefined): string | null {
  const base = (String(fileName ?? "").split(/[\\/]/).pop() ?? "").trim();
  const m = NAME.exec(base);
  if (!m || CAMERA.has(m[1]!.toLowerCase())) return null;
  return `https://${m[1]!.toLowerCase()}.etagi.com/realty/${m[2]}/`;
}
