// Слой нового дизайна тура (владелец TG 3201, 3283): оболочка по кадру и переходник внутри страницы тура. Чистые функции без
// чтения файлов — ими пользуются и показ (`tools/etazhi-stranica/inject-pokaz.ts`), и боевой тур (`tour-novyj.ts`).

/** `vetki` — ветки показа и их исключения от основной страницы (`pokaz-vetki.json`): новое исключение — строка там. */
export type Vetki = Record<string, Record<string, boolean | string>>;
export type Chasti = { css: string; telo: string; i18n: string; skript: string; vid: string; vidCss: string; vetki?: Vetki };

const NACHALO = "<!--pokaz-->";
const KONEC = "<!--/pokaz-->";

/** `</script` и `<!--` внутри вставляемого текста оборвали бы тег — экранируем. */
const vTeg = (s: string): string => s.replace(/<\/(script|style)/gi, "<\\/$1").replace(/<!--/g, "<\\!--");

/** Заглушка в тон (Z45, владелец TG 6410): пока человек с ключом правки (`?k=`) не увидел решённый экран — ни оболочка, ни прежний скелет страницы не рисуются.
 *  Те же правила — в начале `tools/scout/flat215-demo/index.html` (мастер `?staryj=1#plan`): оболочка и мастер сменяют друг друга под одной и той же заглушкой. */
export const ZHDI_CSS = 'html.zhdi::before{content:"Загружаем планировку…";position:fixed;pointer-events:none;inset:0;z-index:2147483646;display:flex;align-items:center;justify-content:center;padding-top:64px;box-sizing:border-box;background:#faf6f0;color:#7a6f66;font:600 15px/1.3 system-ui,-apple-system,"Segoe UI",sans-serif}'
  + 'html.zhdi[data-zl="en"]::before{content:"Loading the layout…"}'
  + 'html.zhdi::after{content:"";position:fixed;pointer-events:none;left:50%;top:50%;width:28px;height:28px;margin:-30px 0 0 -14px;z-index:2147483647;box-sizing:border-box;border:3px solid #e4dbd1;border-top-color:#b06a47;border-radius:50%;animation:zhdiK .9s linear infinite}'
  + '@keyframes zhdiK{to{transform:rotate(360deg)}}';

/** Страница-оболочка. `boevoj` — боевой тур: данные присылает сама страница тура внутри (`window.POKAZ_PROD`). */
export function obolochka(c: Chasti, boevoj?: { lang: "ru" | "en" }, vetka?: string): string {
  const iskl = vetka ? c.vetki?.[vetka] : undefined;
  if (vetka && !iskl) throw new Error(`нет ветки показа «${vetka}» в pokaz-vetki.json`);
  const dannye = iskl?.dannye_iz;                  // данные и тур ветка берёт из папки основной: все относительные адреса оболочки идут туда (<base>), своей папке — только index.html
  if (dannye !== undefined && !(typeof dannye === "string" && /^\/[\w./-]*\/$/.test(dannye) && !dannye.includes(".."))) throw new Error("dannye_iz: нужен абсолютный путь папки с косой на конце");
  const vk = vetka ? `${typeof dannye === "string" ? `<base href="${dannye}">` : ""}<script>window.POKAZ_VETKA=${JSON.stringify({ imya: vetka, isklyucheniya: iskl })};</script>\n` : "";
  const i18n = vTeg(JSON.stringify(JSON.parse(c.i18n)));
  const zhdi = boevoj ? `<style>${ZHDI_CSS}</style><script>/* Z45 */(function(){if(/[?&]k=[A-Za-z0-9_-]{22}(&|$)/.test(location.search))document.documentElement.classList.add("zhdi");})();</script>\n` : "";
  const prod = boevoj ? `<script>window.POKAZ_PROD=${JSON.stringify({ lang: boevoj.lang === "en" ? "en" : "ru" })};</script>\n` : "";
  return `<!doctype html>
<html lang="ru"${boevoj?.lang === "en" ? ' data-zl="en"' : ""}>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="robots" content="noindex,nofollow">
${zhdi}${vk}\
<title>remlab — квартира в 3D</title>
<style>
${vTeg(c.css)}</style>
</head>
<body>
${c.telo}<script>window.POKAZ_I18N=${i18n};</script>
${prod}<script>
${vTeg(c.skript)}</script>
</body>
</html>
`;
}

/** Переходник — перед последним `</body>` страницы; повторный вызов заменяет свою же вставку. Нет `</body>` — страница как есть. */
export function vstavitPerehodnik(stranica: string, c: Chasti): string {
  const bylo = stranica.replace(new RegExp(`${NACHALO}[\\s\\S]*?${KONEC}\\n`), "");
  const at = bylo.lastIndexOf("</body>");
  if (at < 0) return bylo;
  return `${bylo.slice(0, at)}${NACHALO}<style>\n${vTeg(c.vidCss)}</style><script>\n${vTeg(c.vid)}</script>${KONEC}\n${bylo.slice(at)}`;
}
