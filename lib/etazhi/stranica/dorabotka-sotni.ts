// «Доработать» на странице листа сотни (T-20261210-p-dorabotka; совет 262, п.3(а)): переходник вместо `listalka.ts`.
// У этажей листалка — общие переменные скрипта (`nabory`, `tek`, `pokazat`…). У сотни — блок «ЛИСТАЛКА СОТНИ» страницы тура
// (`tools/scout/flat215-demo/index.html`): лист задаёт `?p=<id>`, список — `sheets.json` рядом со страницей, переход — перезагрузка
// (`location.assign`), наружу виден только `window.__pager = { go, state }`. Здесь — то же, что даёт `listalka.ts` (текущий лист, соседи,
// «открыть лист»), но из адреса и `sheets.json`, без обёртки чужих переменных. Окружение (адрес, fetch, pager) передаётся снаружи — тест без браузера.
//
// ВАЖНО для index.html (после слова директора): стрелки, ← → и свайп страницы зовут её внутреннюю `go`, а не `__pager.go`, поэтому
// запрет листания во время рамки/ожидания работает, только если `go` в начале спросит `window.__pager.guard`:
//   if(window.__pager&&window.__pager.guard&&!window.__pager.guard())return;
// Переходник кладёт `guard` в `__pager`; пока строки в странице нет, обёртка действует только на вызовы `__pager.go` снаружи.

import type { Original } from "@/lib/etazhi/stranica/versii";

export type List = { name: string; sheet: string | null; nash: Original };
export type Pager = { go: (step: number) => void; state: () => { id: string; n: number; i: number }; guard?: () => boolean };
export type Sreda = {
  location: { search: string; hash: string; pathname: string };
  /** `document.baseURI` — от него считаются адреса картинок листов. */
  baseURI: string;
  pager: () => Pager | undefined;
  /** Загрузить JSON; сбой или не 200 — null. */
  json: (url: string) => Promise<unknown>;
  assign: (url: string) => void;
};

/** Как у страницы: `?p=` без лишних знаков, не длиннее 40. */
export const idIzAdresa = (search: string): string => (new URLSearchParams(search).get("p") ?? "").replace(/[^a-z0-9-]/g, "").slice(0, 40);

/** Адрес соседнего листа — как `pgUrl` страницы: тот же запрос и якорь, другой `p`. */
export function adresLista(search: string, hash: string, id: string): string {
  const q = new URLSearchParams(search);
  q.set("p", id);
  return `?${q.toString()}${hash}`;
}

/** `sheets.json` → листы; мусор в записях пропускаем, как страница. Нет списка — пусто. */
export function listyIz(j: unknown, baseURI: string): List[] {
  const sheets = (j as { sheets?: unknown } | null)?.sheets;
  if (!Array.isArray(sheets)) return [];
  const out: List[] = [];
  for (const s of sheets as { id?: unknown; list?: unknown }[]) {
    if (typeof s?.id !== "string" || !/^[a-z0-9-]{2,40}$/.test(s.id)) continue;
    const foto = typeof s.list === "string" ? new URL(s.list, baseURI).href : null;
    // `nash` — рисунки версии 1: у сотни это вектор самой страницы тура, а не файлы-SVG; его даёт вызывающий (см. отчёт p6, (б))
    out.push({ name: s.id, sheet: foto, nash: { plans: [], walk: null } });
  }
  return out;
}

type Kryuki = { mozhnoListat: () => boolean; priSmene: () => void };

export function sdelatListalkuSotni(sreda: Sreda) {
  let listy: List[] = [];
  const naiti = (name: string) => {
    const j = listy.findIndex((x) => x.name === name);
    return j >= 0 ? { i: 0, j, nabor: { pw: null, listy }, x: listy[j]! } : null;
  };
  return {
    /** Загрузить `sheets.json`; false — нет файла или листа страницы в нём (страница без листалки — кнопки «Доработать» тоже нет). */
    async zagruzit(): Promise<boolean> {
      listy = listyIz(await sreda.json(new URL("sheets.json", sreda.baseURI).href), sreda.baseURI);
      return listy.some((x) => x.name === idIzAdresa(sreda.location.search));
    },
    zagruzheno: (): boolean => listy.length > 0,
    tekushij(): List {
      const x = naiti(idIzAdresa(sreda.location.search));
      if (!x) throw new Error("лист страницы не найден в sheets.json");
      return x.x;
    },
    /** Листы набора и место текущего среди них (набор у сотни один). */
    sosedi(): { listy: List[]; mesto: number } {
      return { listy, mesto: Math.max(0, listy.findIndex((x) => x.name === idIzAdresa(sreda.location.search))) };
    },
    naiti,
    /** Открыть лист по месту в списке (перезагрузка страницы, как у самой листалки); `i` — номер набора, он один. */
    otkrytList(_i: number, j: number): void {
      const x = listy[j];
      if (x) sreda.assign(sreda.location.pathname + adresLista(sreda.location.search, sreda.location.hash, x.name));
    },
    /** Запрет листания и сброс экрана при смене листа. → пустая функция: у страницы сотни перерисовка — это перезагрузка, ей руками не нужна. */
    obernut(k: Kryuki): () => void {
      const pg = sreda.pager();
      if (!pg) return () => {};
      const go0 = pg.go;
      pg.go = (d) => { if (k.mozhnoListat()) { k.priSmene(); go0(d); } };
      pg.guard = () => { if (!k.mozhnoListat()) return false; k.priSmene(); return true; };
      return () => {};
    },
  };
}
