// Страница тура пробы (план agent-trial-08): тот же HTML, что `/demo`, плюс «песочница» первым скриптом в `<head>` —
// выполняется ДО любого кода страницы (первый скрипт читает адрес, `?s=` и хранилище раньше, чем придут данные).
// Режим показа включается полем данных `D.trial`; здесь — только то, что должно действовать всегда и с первого байта.

import { CARD_KEY_RE } from "@/contracts/trial-cards";
import FON_TRY from "@/tools/floorplan/etazhi/rules/fon-try.json";
import PLAN_EDITOR from "@/tools/scout/rules/plan-editor.json";
import TUR_EKRAN from "@/tools/scout/rules/tur-ekran.json";
import { DOOR_NO_SWING } from "./plan-edit";
import { partners } from "@/lib/partners/registry";
import DORABOTKA_CFG from "@/lib/trial/dorabotka.json";
import { dorabotkaTryOn } from "@/lib/trial/dorabotka-switch";
import { fonFotoOn } from "@/lib/trial/fon-switch";
import { confirmStepText } from "@/lib/trial/steps";
import { beaconJs } from "@/lib/usage/tour-beacon";
import { TOKEN_RE } from "@/lib/token";

/** Что нельзя делать со страницы пробы никогда: любые ручки `/api/*` (кадры, заявка менеджеру, коллекции, счётчики) и реестр кадров. */
const BLOCK = String.raw`/^\/(?:api|test\/share)(?:\/|$)/`;

/** Две ссылки задания: агент смотрит без опроса, покупатель начинает с опроса. Ключ правки `k` (Р1) — только в ссылке агента
 *  покупатель его никогда не получает. Копируются только на странице ожидания `/try/<id>` — в самом туре блока ссылок нет (T-20261109-35).
 *  Без косой перед `?` — без перехода 308 (T-20261111-23, `i18n.ts:tourHref`). */
export const tourLinks = (id: string, k?: string | null): { agent: string; buyer: string } => ({
  agent: `/try/${id}/tour?quiz=0${k && TOKEN_RE.test(k) ? `&k=${k}` : ""}`,
  buyer: `/try/${id}/tour?quiz=1`,
});

/** Ручки `/api/*`, которые песочница пропускает, — «Обустроить» и «размеры своими словами» (Р2-текст) ЭТОГО задания и только через fetch
 *  (право — ключом на сервере). */
export const rebuildPath = (id: string): string => `/api/trial/${id}/rebuild`;
export const listingPath = (id: string): string => `/api/trial/${id}/listing`;
/** Фото нейросети ЭТОГО задания (T-20261109-34): заказ — через свою ручку (доверие к размерам и суточный предел — на сервере), кадры из
 *  3D — на общую загрузку `/api/render/frame`, ход — опросом `/api/job?id=` (оба — сервис кадров с его IP-пределом). Всё остальное
 *  `/api/*` закрыто, как было; `sendBeacon` — закрыт целиком. */
export const photoPath = (id: string): string => `/api/trial/${id}/photo`;
/** Правка комнаты ЭТОГО задания (T-20261110-36): имя и габариты с плана тура; право — ключом на сервере. */
export const roomEditPath = (id: string): string => `/api/trial/${id}/room-edit`;
/** Окна и двери ЭТОГО задания (T-20261110-39): проёмы одной панели плана тура; право — ключом на сервере. */
export const openingEditPath = (id: string): string => `/api/trial/${id}/opening-edit`;
/** «Подтвердить планировку» ЭТОГО задания (T-20261111-16): одна пересборка на все черновики правок; право — ключом на сервере. */
export const confirmPath = (id: string): string => `/api/trial/${id}/confirm`;
/** «Поправить рамкой» ЭТОГО задания (Z44, К0): запрос с рамками, «принять / вернуть / отменить» и статус — одна ручка; только через fetch страницы агента,
 *  право — ключом `k` на сервере и выключателем `TRIAL_DORABOTKA` (по умолчанию ВЫКЛ). Чужое задание песочница не пропускает (путь с `id` этого задания). */
export const dorabotkaPath = (id: string): string => `/api/trial/${id}/dorabotka`;
/** «Планировка некорректна» ЭТОГО задания (Z44, К13): запрос без query, ключ `k` — в теле; чужое задание песочница не пропускает. */
export const nekorrektnaPath = (id: string): string => `/api/trial/${id}/nekorrektna`;
/** Чтение черновиков правок и хода пересборки ЭТОГО задания (T-20261111-16) — GET только с `?k=<ключ правки>` (и ничем больше). */
export const editsPath = (id: string): string => `/api/trial/${id}/edits`;
export const rebuildStatusPath = (id: string): string => `/api/trial/${id}/rebuild-status`;
/** Готовые фото ЭТОГО задания (T-20261112-115): покупатель — без поиска, агент — с `?k=` (ворота как у данных тура). Заказ фото
 *  (`photoPath`) агент тоже шлёт с `?k=` — так сервер пишет, кто снимал. */
export const photosPath = (id: string): string => `/api/trial/${id}/photos`;
/** Пульс страницы агента (Z30 Ф6, фото сразу): «страница открыта». Шлёт его сам загрузчик ниже настоящим `fetch` (до обёртки песочницы), не страница — поэтому в списке пропуска его нет. */
export const pulsePath = (id: string): string => `/api/trial/${id}/pulse`;
/** Пульс раз в `PULSE_EVERY_MS`, пока вкладка на виду и не дольше `PULSE_MAX_MS` с открытия (фото сразу нужно около публикации мебели, не весь день); только в ссылке агента (`?k=`). Выключен — пусто. */
const PULSE_EVERY_MS = 30_000, PULSE_MAX_MS = 40 * 60_000;
export const pulseJs = (id: string, on: boolean): string => (!on ? "" : `
(function(){var m=/[?&]k=([A-Za-z0-9_-]{22})(?:&|$)/.exec(location.search);if(!m||!F)return;var U=${JSON.stringify(pulsePath(id))}+'?k='+m[1],t0=Date.now(),T;
function go(){if(document.visibilityState!=='visible')return;try{F.call(window,U,{method:'POST',keepalive:true,cache:'no-store'}).catch(function(){});}catch(e){}}
go();T=setInterval(function(){if(Date.now()-t0>${PULSE_MAX_MS})clearInterval(T);else go();},${PULSE_EVERY_MS});})();`);
/** «Доработать» на странице сотни (T-20261211-dorabotka): три ручки ВЛАДЕЛЬЦА (с ручной правкой названия/площади), только с `?o=<ключ>` и известными параметрами. Право — ключом и выключателем
 *  ETAZHI_DORABOTKA на сервере; здесь пропуск лишь для того, чтобы запрос страницы дошёл. Выключатель `dorabotka` в `tur-ekran.json` (false — пропуска нет). */
export const DORABOTKA_PATHS = ["/api/etazhi/dorabotka", "/api/etazhi/dorabotka/reshenie", "/api/etazhi/dorabotka/ruchnaya"];
const dorabotkaJs = (): string => JSON.stringify((TUR_EKRAN as Record<string, unknown>).dorabotka === false ? [] : DORABOTKA_PATHS);
const FRAME_PATH = "/api/render/frame";
const JOB_PATH = "/api/job";

/** ОТДЕЛКА ЗАСТРОЙЩИКА В ТУРЕ (T-20261110-37 Г, план `tour-as-demo-01`): своего застройщика у пробы нет — группы пола и стен берутся
 *  карточкой квартиры витрины `/demo` (`sources.demoData`) или её британского двойника (`enTwin`), как в /demo. Только чтение карточки
 *  (`app/api/apartments/[id]`: без записи и счётчиков, общий предел чтения) и только `?lang=ru|en&demo=1`; другие квартиры — отказ.
 *  Тот же выбор id — у сборщика (`trial_bundle.dev_flat` → `D.trial.dev_flat`). */
export function devCardPaths(list = partners()): string[] {
  const apts = list.flatMap((p) => p.apartments);
  const own = apts.filter((a) => a.sources?.demoData === "/demo/demo-data.json");
  const ids = new Set(own.flatMap((a) => (a.enTwin ? [a.id, a.enTwin] : [a.id])));
  // id вставляется в скрипт песочницы — только безопасные символы (как `index.html:flatId`)
  return [...ids].filter((id) => /^[a-z0-9-]{2,40}$/.test(id)).sort().map((id) => `/api/apartments/${id}`);
}

/** Карта готовых снимков карточек в скрипт: только проверенные ключи и адреса, `<` экранирован (не закроет `<script>`). */
function cardsJs(cards: Record<string, string>): string {
  const ok = Object.entries(cards).filter(([k, u]) => CARD_KEY_RE.test(k) && /^cards\/[a-f0-9]{16}\.jpg$/.test(u));
  return JSON.stringify(Object.fromEntries(ok)).replace(/</g, "\\u003c");
}

/** Тексты шагов после «Подтвердить» (RU/EN) — из `steps.ts` (один источник со списком шагов задания); `<` экранирован. */
const stepsJs = (): string => JSON.stringify({ ru: confirmStepText("ru"), en: confirmStepText("en") }).replace(/</g, "\\u003c");

/** Пределы редактора плана (`tools/scout/rules/plan-editor.json`, фаза 2 плана try-redaktor-plana-01) → `window.__TOUR_EDITOR`: только числа
 *  (`_why` с источниками остаются в файле). Страница читает их поверх запасных значений `TRED_DEF` — своего второго набора нет. */
export const editorLimits = (): Record<string, number> =>
  Object.fromEntries(Object.entries(PLAN_EDITOR).flatMap(([k, v]): [string, number][] => (!k.startsWith("_") && typeof v === "number" && Number.isFinite(v) ? [[k, v]] : [])));
/** Z30 Ф5: выключатели «фоновой сборки 3D» (`tools/floorplan/etazhi/rules/fon-try.json` — один файл с воркером) → страница агента: `fon_mebel` (мебель по ответу
 *  нейросети публикуется сразу после «стен» — страница её ждёт и обновляется), `fon_prefetch` (модели комнат качаются на устройство сразу, не дожидаясь «3D»). По умолчанию оба false. */
export const fonEkran = (): Record<string, boolean> => ({ fon_mebel: (FON_TRY as Record<string, unknown>).mebel_srazu === true, fon_prefetch: (FON_TRY as Record<string, unknown>).prefetch_srazu === true });
/** Выключатели экрана тура (`tools/scout/rules/tur-ekran.json`) → `window.__TOUR_EKRAN`: только значения (`_why` остаются в файле). */
const ekranJs = (dop: Record<string, boolean>): string => JSON.stringify({ ...Object.fromEntries(Object.entries(TUR_EKRAN).filter(([k, v]) => !k.startsWith("_") && (typeof v === "boolean" || typeof v === "number"))), ...fonEkran(), ...dorabotkaEkran(), ...dorabotkaLim(), ...dop }).replace(/</g, "\\u003c");
/** Z44: выключатель «Поправить рамкой» (`TRIAL_DORABOTKA=1`, по умолчанию ВЫКЛ) → `window.__TOUR_EKRAN.dorabotka_try` (кнопка «Редактировать» и табы; страница показывает их только агенту с ключом до «Подтвердить»). */
export const dorabotkaEkran = (): Record<string, boolean> => ({ dorabotka_try: dorabotkaTryOn() });
/** Z44 К7: числа рамок и ожидания для страницы (`lib/trial/dorabotka.json` — единственный источник): правок, рамок, «обычно N–M минут».
 *  Выключено — пусто (страница без чисел рамок не показывает). Отдельно от `dorabotkaEkran`: у того ровно одно булево поле. */
export const dorabotkaLim = (on: boolean = dorabotkaTryOn()): Record<string, number> => on ? {
  dorabotka_pravok: DORABOTKA_CFG.pravok_max, dorabotka_ramok: DORABOTKA_CFG.ramok_max,
  dorabotka_ozh_min: DORABOTKA_CFG.ozhidanie_min_min, dorabotka_ozh_max: DORABOTKA_CFG.ozhidanie_max_min,
} : {};
const editorJs = (): string => JSON.stringify({ ...editorLimits(), bez_otkryvaniya: DOOR_NO_SWING }).replace(/</g, "\\u003c");

/** `version` — номер результата на момент отдачи HTML: страница опрашивает `version.json` и обновляется, когда он вырастет.
 *  `cards` — готовые снимки карточек комнат «ключ расстановки → адрес» (`tour-cards.ts:pageCards`, T-20261112-29).
 *  `usage` — вставить маяк использования покупателя (Z149-s1, `lib/usage/tour-beacon.ts`): только когда его просит маршрут (покупатель, выключатель сбора включён);
 *  по умолчанию — страница ровно та же, что была (тот же HTML и метка кэша). */
export function injectTour(html: string, id: string, version = 0, cards: Record<string, string> = {}, ekran: Record<string, boolean> = {}, usage = false): string {
  if (!TOKEN_RE.test(id)) throw new Error("bad id");
  const m = html.match(/<head[^>]*>/i);
  if (!m || m.index === undefined) throw new Error("no head");
  const prefix = `trial:${id}:`;
  const boot = `<script>(function(){
window.__TOUR_VER=${Number.isInteger(version) ? version : 0};
window.__TOUR_CARDS=${cardsJs(cards)};
window.__TOUR_STEPS=${stepsJs()};
window.__TOUR_EDITOR=${editorJs()};
window.__TOUR_EKRAN=${ekranJs(ekran)};
var PRE=${JSON.stringify(prefix)};
if(!/\\/$/.test(location.pathname))history.replaceState(history.state,'',location.pathname+'/'+location.search+location.hash);
var P=Storage.prototype,G=P.getItem,S=P.setItem,R=P.removeItem,K=P.key,L=Object.getOwnPropertyDescriptor(P,'length');
function own(s){var o=[],n=L.get.call(s),i,k;for(i=0;i<n;i++){k=K.call(s,i);if(k&&k.indexOf(PRE)===0)o.push(k);}return o;}
P.getItem=function(k){return G.call(this,PRE+k);};
P.setItem=function(k,v){return S.call(this,PRE+k,v);};
P.removeItem=function(k){return R.call(this,PRE+k);};
P.key=function(i){var k=own(this)[i];return k==null?null:k.slice(PRE.length);};
P.clear=function(){own(this).forEach(function(k){R.call(this,k);},this);};
Object.defineProperty(P,'length',{configurable:true,enumerable:true,get:function(){return own(this).length;}});
var BLOCK=${BLOCK};
var OK=${JSON.stringify([rebuildPath(id), listingPath(id), photoPath(id), photosPath(id), roomEditPath(id), openingEditPath(id), confirmPath(id), dorabotkaPath(id), nekorrektnaPath(id), FRAME_PATH])},JOB=${JSON.stringify(JOB_PATH)},DOR=${dorabotkaJs()},DEV=${JSON.stringify(devCardPaths())},KEYED=${JSON.stringify([editsPath(id), rebuildStatusPath(id), photoPath(id), photosPath(id), dorabotkaPath(id)])};
function fine(x){return x.search?((DOR.indexOf(x.pathname)>=0&&/^\\?o=[A-Za-z0-9_-]{32,128}(?:&(?:stranica|list|plan|tur|id)=[A-Za-z0-9_-]{1,128})*$/.test(x.search))||(x.pathname===JOB&&/^\\?id=[A-Za-z0-9_-]{1,64}$/.test(x.search))||(DEV.indexOf(x.pathname)>=0&&/^\\?lang=(?:ru|en)&demo=1$/.test(x.search))||(KEYED.indexOf(x.pathname)>=0&&/^\\?k=[A-Za-z0-9_-]{22}$/.test(x.search))):OK.indexOf(x.pathname)>=0;}
function bad(u,ok){try{var x=new URL(String(u),document.baseURI);return x.origin===location.origin&&BLOCK.test(x.pathname)&&!(ok&&fine(x));}catch(e){return false;}}
var F=window.fetch;
window.fetch=function(i,o){if(bad(i&&i.url||i,1))return Promise.resolve(new Response('{"ok":false,"error":"trial"}',{status:403,headers:{'content-type':'application/json'}}));return F.call(window,i,o);};
if(navigator.sendBeacon){var B=navigator.sendBeacon.bind(navigator);navigator.sendBeacon=function(u,d){return bad(u)?true:B(u,d);};}
${pulseJs(id, fonFotoOn())}
${usage ? beaconJs(id) : ""}
})();</script>`;
  const at = m.index + m[0].length;
  return html.slice(0, at) + boot + html.slice(at);
}
