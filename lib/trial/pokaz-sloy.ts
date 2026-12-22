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

/** СТОРОЖ И КАРТОЧКА ОШИБКИ (Z114, владелец TG 4443/4455/4507/4508: у одного человека — свежий Edge и Яндекс на Windows 11 — пустая тёмная страница,
 *  снимков от него не будет). При ЛЮБОМ сбое — светлая карточка, которую можно сфотографировать и прислать: код, шаг (оформление / скрипт /
 *  данные квартиры / данные тура / фото / 3D), текст сбоя, браузер с версией, есть ли WebGL, время с поясом, адрес; кнопки «Обновить» и,
 *  где можно, «Повторить». На ES5 и без обратных косых (проверка в тесте): разбирается любым браузером — старый браузер не осилит основной
 *  скрипт (ES2020, `?.`), но карточку покажет. Стоит ДО основного скрипта; API — `window.pokazOshibka({shag, kod, tekst, sovet?, myagko?, mesto?,
 *  povtor?})` (`myagko` — карточка поверх вида в `mesto`, а не на весь экран), `pokazOshibka.ubrat(kod?)`; `window.pokazStrazh.css()/.ok()` —
 *  оформление пришло / основной скрипт дошёл до конца.
 *  Маленький первый ответ (`obolochkaFaily`, у `<html>` класс `pz-gruz`): тело скрыто, пока не пришли оформление и скрипт, сверху «Загружаем…»;
 *  не пришли за 25 с — карточка E-DOLGO (связь режется или очень медленная), пришли позже — карточка уходит сама.
 *  Ловит сам: ошибку скрипта до его конца (E-SKRIPT; синтаксис — совет обновить браузер), файл скрипта или оформления не загрузился
 *  (E-SKRIPT-SET, E-OFORM), скрипт не дошёл до конца к разбору страницы (E-SKRIPT-NE-DOSHEL), 25 с без скрипта (E-DOLGO). Данные квартиры,
 *  фото и 3D сообщает основной скрипт (E-DANNYE, E-FOTO, E-3D…); картинки и прочие файлы сторож не трогает. */
export const STRAZH = `(function(){var w=window,d=document,n=navigator,de=d.documentElement,
nado=(" "+de.className+" ").indexOf(" pz-gruz ")>=0,cssOk=!nado,skOk=false,karta=null,gl=null;
function ru(){var m=/[?&]lang=(ru|en)(&|$)/.exec(location.search);if(m)return m[1]==="ru";if(w.POKAZ_PROD)return w.POKAZ_PROD.lang!=="en";return /^ru/i.test(n.language||n.userLanguage||"");}
function el(t,css,txt){var e=d.createElement(t);if(css)e.style.cssText=css;if(txt!=null)e.appendChild(d.createTextNode(txt));return e;}
function dd(x){return (x<10?"0":"")+x;}
function vremya(){var t=new Date(),o=-t.getTimezoneOffset(),a=Math.abs(o);return dd(t.getDate())+"."+dd(t.getMonth()+1)+"."+t.getFullYear()+" "+dd(t.getHours())+":"+dd(t.getMinutes())+":"+dd(t.getSeconds())+" UTC"+(o<0?"-":"+")+Math.floor(a/60)+(a%60?":"+dd(a%60):"");}
function brauzer(){var u=n.userAgent||"",m,i,s=[["Edg","Edge"],["YaBrowser","Yandex"],["OPR","Opera"],["SamsungBrowser","Samsung"],["Firefox","Firefox"],["FxiOS","Firefox"],["CriOS","Chrome"],["Chrome","Chrome"],["Version","Safari"]],
o=/Windows/.test(u)?"Windows":/iPhone|iPad|iPod/.test(u)?"iOS":/Android/.test(u)?"Android":/Mac OS X/.test(u)?"macOS":/Linux/.test(u)?"Linux":"";
for(i=0;i<s.length;i++){m=new RegExp(s[i][0]+"/([0-9.]+)").exec(u);if(m)return s[i][1]+" "+m[1]+(o?", "+o:"");}return (u||"?").slice(0,140);}
function webgl(){if(gl===null){gl=false;try{var c=d.createElement("canvas"),g=c.getContext("webgl2")||c.getContext("webgl")||c.getContext("experimental-webgl");
if(g){gl=true;var x=g.getExtension("WEBGL_lose_context");if(x)x.loseContext();}}catch(e){}}return gl;}
var SHAG={ru:{html:"страница",oform:"оформление",skript:"скрипт страницы",dannye:"данные квартиры",tur:"данные тура",foto:"фото","3d":"3D"},
en:{html:"page",oform:"styles",skript:"page script",dannye:"flat data",tur:"tour data",foto:"photo","3d":"3D"}};
function ubrat(kod){if(karta&&(!kod||karta.kod===kod)){if(karta.e.parentNode)karta.e.parentNode.removeChild(karta.e);karta=null;}}
function zhdu(vkl){var z=d.getElementById("pokaz-zhdu");if(!vkl){if(z&&z.parentNode)z.parentNode.removeChild(z);return;}if(z)return;
z=el("div","position:fixed;top:0;left:0;right:0;bottom:0;z-index:2147483000;display:flex;align-items:center;justify-content:center;background:#faf6f0;color:#7a6f66;font:600 15px/1.3 system-ui,-apple-system,'Segoe UI',Roboto,Arial,sans-serif",ru()?"Загружаем…":"Loading…");
z.id="pokaz-zhdu";de.appendChild(z);}
function oshibka(o){o=o||{};var r=ru(),L=r?"ru":"en",fat=!o.myagko,i;if(karta&&(karta.kod===o.kod||(karta.fat&&!fat)))return;ubrat();if(fat)zhdu(false);
var e=el("div",(fat?"position:fixed;top:0;left:0;right:0;bottom:0;z-index:2147483600;":"position:absolute;left:50%;top:50%;z-index:30;width:440px;max-width:calc(100% - 24px);max-height:calc(100% - 24px);-webkit-transform:translate(-50%,-50%);transform:translate(-50%,-50%);border-radius:16px;box-shadow:0 8px 30px rgba(0,0,0,.18);")
+"display:flex;flex-direction:column;align-items:center;justify-content:center;padding:22px;box-sizing:border-box;overflow:auto;background:#faf6f0;color:#222224;text-align:center;font:14px/1.4 system-ui,-apple-system,'Segoe UI',Roboto,Arial,sans-serif");
e.id="pokaz-oshibka";e.setAttribute("role","alert");e.setAttribute("data-kod",o.kod||"");
e.appendChild(el("b","font-size:17px;margin-bottom:6px",fat?(r?"Страница не открылась":"The page did not open"):(r?"Не загрузилось":"Did not load")));
e.appendChild(el("p","margin:0 0 12px;max-width:400px;color:#6d655e",o.sovet||(r?"Нажмите «Обновить». Не помогло — сфотографируйте экран с этим окном и пришлите нам.":"Press “Reload”. If it does not help, take a screenshot of this box and send it to us.")));
var t=el("div","text-align:left;width:100%;max-width:400px;padding:10px 14px;margin-bottom:14px;box-sizing:border-box;background:#fff;border:1px solid #e7e5e3;border-radius:10px;font:12.5px/1.5 ui-monospace,Consolas,Menlo,monospace;color:#3a3633;word-break:break-word;-webkit-user-select:text;user-select:text"),
str=[[r?"Код":"Code",o.kod||"E-?"],[r?"Шаг":"Step",SHAG[L][o.shag]||o.shag||"?"],[r?"Сбой":"Error",String(o.tekst||"?").slice(0,220)],[r?"Браузер":"Browser",brauzer()],
["WebGL",webgl()?(r?"есть":"yes"):(r?"нет":"no")],[r?"Время":"Time",vremya()],[r?"Адрес":"Address",(location.pathname+location.search).slice(0,120)]];
for(i=0;i<str.length;i++)t.appendChild(el("div","",str[i][0]+": "+str[i][1]));e.appendChild(t);
var kn=el("div","display:flex;gap:10px;flex-wrap:wrap;justify-content:center"),KN="padding:11px 22px;border-radius:999px;font-weight:600;font-size:14px;font-family:inherit;cursor:pointer;",
b=el("button",KN+"border:0;background:#b06a48;color:#fff",r?"Обновить":"Reload");b.type="button";b.onclick=function(){location.reload();};
if(o.povtor){var p=el("button",KN+"border:1px solid #b06a48;background:#fff;color:#b06a48",r?"Повторить":"Try again");p.type="button";p.onclick=function(){ubrat();o.povtor();};kn.appendChild(p);}
kn.appendChild(b);e.appendChild(kn);(fat?de:(o.mesto||d.body||de)).appendChild(e);karta={e:e,kod:o.kod,fat:fat};
try{console.error("[pokaz] "+(o.kod||"")+" "+(o.tekst||""));}catch(x){}}
oshibka.ubrat=ubrat;w.pokazOshibka=oshibka;
function gotovo(){if(!cssOk||!skOk)return;de.className=(" "+de.className+" ").split(" pz-gruz ").join(" ").replace(/^ +| +$/g,"");zhdu(false);ubrat("E-DOLGO");}
w.pokazStrazh={css:function(){cssOk=true;gotovo();},ok:function(){w.__POKAZ_OK=1;skOk=true;gotovo();}};
if(nado)zhdu(true);
else if(!w.POKAZ_PROD){var g=d.getElementById("gruz"),gt=d.getElementById("gtext");if(g&&gt){gt.innerHTML="";gt.appendChild(d.createTextNode(ru()?"Загружаем…":"Loading…"));g.hidden=false;}}
function imya(u){return String(u||"").split("?")[0].split("/").pop();}
function skBeda(kod,tekst,sovet){if(skOk)return;var g=d.getElementById("gruz");if(g)g.hidden=true;oshibka({shag:"skript",kod:kod,tekst:tekst,sovet:sovet});}
if(w.addEventListener){
w.addEventListener("error",function(ev){var t=ev&&ev.target,tag=t&&t.tagName,r=ru();
if(tag==="SCRIPT")return skBeda("E-SKRIPT-SET",(r?"не загрузился файл ":"file did not load: ")+imya(t.src));
if(tag==="LINK"){if(!cssOk)oshibka({shag:"oform",kod:"E-OFORM",tekst:(r?"не загрузился файл ":"file did not load: ")+imya(t.href)});return;}
if(tag)return;
var m=String((ev&&ev.message)||"error"),f=ev&&ev.filename?" ("+imya(ev.filename)+":"+(ev.lineno||0)+")":"";
skBeda("E-SKRIPT",m+f,/syntax|unexpected|expected|token/i.test(m)?(r?"Похоже, браузер устарел: обновите его или откройте ссылку в свежем Chrome, Edge, Safari или Firefox.":"Your browser seems outdated: update it or open the link in a recent Chrome, Edge, Safari or Firefox."):"");},true);
w.addEventListener("unhandledrejection",function(ev){var x=ev&&ev.reason;skBeda("E-SKRIPT",String((x&&x.message)||x||"promise"));});
d.addEventListener("DOMContentLoaded",function(){setTimeout(function(){if(!karta)skBeda("E-SKRIPT-NE-DOSHEL",ru()?"скрипт страницы не выполнился до конца":"the page script did not finish");},0);});}
setTimeout(function(){if(karta||(cssOk&&skOk))return;var ne=[],r=ru();if(!cssOk)ne.push(r?"оформление":"styles");if(!skOk)ne.push(r?"скрипт":"script");
oshibka({shag:skOk?"oform":"skript",kod:"E-DOLGO",tekst:(r?"за 25 с не пришло: ":"not received in 25 s: ")+ne.join(", "),
sovet:r?"Связь обрывается или очень медленная. Нажмите «Обновить»; не помогло — сфотографируйте экран с этим окном и пришлите нам.":"The connection is breaking or very slow. Press “Reload”; if it does not help, send us a screenshot of this box."});},25000);
})();`;

/** Конец основного скрипта: сторожу — «дошёл» (без сторожа — прежний признак). */
const OK = ";window.pokazStrazh?window.pokazStrazh.ok():(window.__POKAZ_OK=1);";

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
${OK}</script>
</body>
</html>
`;
}

/** Имена вынесенных файлов показа (рядом с `index.html`). */
export const VYNOS = { css: "pokaz-oform.css", js: "pokaz-skript.js" } as const;

/** Метка версии файла в адресе (`?v=`): FNV-1a 32 — новая сборка не берёт старую копию из кэша. */
export function metka(s: string): string {
  let h = 0x811c9dc5;
  for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 0x01000193) >>> 0; }
  return h.toString(16).padStart(8, "0");
}

/** Показ МАЛЕНЬКИМ ПЕРВЫМ ОТВЕТОМ (Z114): `index.html` — разметка, сторож и ссылки (≈ 10 КБ, сжатый ≈ 4 КБ), оформление и скрипт — своими файлами.
 *  Зачем: сервер сжимает страницу zstd ОДНИМ куском (38 КБ сжатых для прежних 111 КБ) — пока кусок не пришёл целиком, браузеру показать нечего;
 *  у части людей в РФ связь с зарубежным сервером замирает после первых ≈ 16 КБ (Москва check-host ru1: страница 38 КБ — нет ответа 25 с,
 *  главная 8,5 КБ — открылась) — и человек видит пустую страницу без названия. Маленький первый ответ доходит целиком: человек видит «Загружаем…»,
 *  а если скрипт или оформление не дойдут — карточку ошибки сторожа (E-DOLGO и др.). Оформление грузится не блокируя показ (иначе и карточка ждала бы
 *  его), тело скрыто до прихода обоих (класс `pz-gruz`). Ветки (`index-<ветка>.html`, своя `<base>`) и боевой тур — прежней одной страницей. */
export function obolochkaFaily(c: Chasti): Record<string, string> {
  const css = c.css;
  const js = `window.POKAZ_I18N=${JSON.stringify(JSON.parse(c.i18n))};\n${c.skript}\n${OK}\n`;
  const index = `<!doctype html>
<html lang="ru" class="pz-gruz">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="robots" content="noindex,nofollow">
<title>remlab — квартира в 3D</title>
<style>html.pz-gruz body{visibility:hidden}</style>
<script>${STRAZH}</script>
<link rel="stylesheet" href="${VYNOS.css}?v=${metka(css)}" media="print" onload="this.media='all';window.pokazStrazh&&pokazStrazh.css()">
</head>
<body>
${c.telo}<script src="${VYNOS.js}?v=${metka(js)}"></script>
</body>
</html>
`;
  return { "index.html": index, [VYNOS.css]: css, [VYNOS.js]: js };
}

/** Переходник — перед последним `</body>` страницы; повторный вызов заменяет свою же вставку. Нет `</body>` — страница как есть. */
export function vstavitPerehodnik(stranica: string, c: Chasti): string {
  const bylo = stranica.replace(new RegExp(`${NACHALO}[\\s\\S]*?${KONEC}\\n`), "");
  const at = bylo.lastIndexOf("</body>");
  if (at < 0) return bylo;
  return `${bylo.slice(0, at)}${NACHALO}<style>\n${vTeg(c.vidCss)}</style><script>\n${vTeg(c.vid)}</script>${KONEC}\n${bylo.slice(at)}`;
}
