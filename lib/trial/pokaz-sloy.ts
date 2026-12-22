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
export const ZHDI_CSS = 'html.zhdi::before,html.pg-wait::before{content:"Пожалуйста, подождите…";position:fixed;pointer-events:none;inset:0;z-index:2147483646;display:flex;align-items:center;justify-content:center;padding-bottom:46px;box-sizing:border-box;background:#faf6f0;color:#7a6f66;font:600 15px/1.3 system-ui,-apple-system,"Segoe UI",sans-serif}'
  + 'html.zhdi[data-zl="en"]::before,html.pg-wait.pg-en::before{content:"Please wait…"}'
  + 'html.zhdi::after,html.pg-wait::after{content:"";position:fixed;pointer-events:none;left:50%;top:50%;width:min(240px,62vw);height:8px;margin-top:6px;transform:translateX(-50%);z-index:2147483647;border-radius:999px;background:linear-gradient(90deg,transparent,#b06a47 28%,#b06a47 72%,transparent) 0 0/42% 100% no-repeat #e6d6cc;animation:zhdiK 1.1s ease-in-out infinite alternate}'
  + '@keyframes zhdiK{to{background-position:100% 0}}';

/** СТОРОЖ ЧЁРНОГО ЭКРАНА (Z114, владелец TG 4443/4455: у одного человека страница чёрная, у остальных работает). Основной скрипт оболочки
 *  написан на ES2020 (`?.`, `??`): в браузере старше (Chrome < 80, Safari < 13.1, Firefox < 74) он не разбирается целиком, и человек видит
 *  пустую сцену и пустую колонку. Сторож — на ES5 (проверка в тесте), стоит ДО основного скрипта: показывает «Загружаем…», пока нет данных
 *  (кроме боевого тура — там своя заглушка), а если основной скрипт не дошёл до конца (`__POKAZ_OK`) — по ошибке скрипта или к концу разбора
 *  страницы (DOMContentLoaded: встроенные скрипты к нему уже выполнены, медленная сеть ложной тревоги не даёт) — говорит, что делать: обновить
 *  браузер или открыть ссылку в другом. Ошибки картинок и файлов сюда не попадают (они не всплывают до window). */
export const STRAZH = `(function(){var w=window,d=document,ru=function(){var m=/[?&]lang=(ru|en)(&|$)/.exec(location.search);if(m)return m[1]==="ru";\
if(w.POKAZ_PROD)return w.POKAZ_PROD.lang!=="en";return /^ru/i.test(navigator.language||navigator.userLanguage||"");},\
tx=function(e,s){e.appendChild(d.createTextNode(s));return e;},\
beda=function(){if(w.__POKAZ_OK||w.__pokazBeda)return;w.__pokazBeda=1;var e=d.getElementById("empty"),g=d.getElementById("gruz"),r=ru();if(g)g.hidden=true;if(!e)return;\
e.hidden=false;e.className+=" beda";e.innerHTML="";var k=d.createElement("button");k.type="button";k.onclick=function(){location.reload();};\
e.appendChild(tx(d.createElement("b"),r?"Страница не открылась в этом браузере":"The page did not open in this browser"));\
e.appendChild(tx(d.createElement("p"),r?"Обновите браузер или откройте ссылку в свежем Chrome, Edge, Safari или Firefox.":"Please update your browser or open the link in a recent Chrome, Edge, Safari or Firefox."));\
e.appendChild(tx(k,r?"Обновить страницу":"Reload the page"));};\
if(!w.POKAZ_PROD){var g=d.getElementById("gruz"),t=d.getElementById("gtext");if(g&&t){t.innerHTML="";tx(t,ru()?"Загружаем…":"Loading…");g.hidden=false;}}\
if(w.addEventListener){w.addEventListener("error",function(){setTimeout(beda,0);});d.addEventListener("DOMContentLoaded",function(){setTimeout(beda,0);});}})();`;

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
${prod}<script>${STRAZH}</script>
<script>
${vTeg(c.skript)}
;window.__POKAZ_OK=1;</script>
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
