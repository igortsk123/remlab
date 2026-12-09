// «Доработать»: всё, что берётся у самой листалки (`listalka.html`) — её общие переменные и функции.
// Скрипт листалки обычный (не модуль): объявленное в нём видно по имени, функции можно обернуть.

import type { Original } from "@/lib/etazhi/stranica/versii";

export type List = { name: string; sheet: string | null; nash: Original };
export type Nabor = { pw: string | null; listy: List[] };

declare let nabory: Nabor[];
declare let tek: number;
declare let n: number;
// eslint-disable-next-line @typescript-eslint/no-unused-vars -- переменная скрипта листалки, ей только присваиваем
declare let vid: string;
declare let shag: (d: number) => void;
declare let pokazat: () => void;
declare let plan: (nabor: Nabor, x: List) => void;
declare function uvelichit(da: boolean): void;

export const zagruzheno = (): boolean => nabory.length > 0;
/** Показать лист заново — со всеми крюками. */
export const pokazatSnova = (): void => pokazat();
export const tekushij = (): List => nabory[tek]!.listy[n]!;
/** Листы показанного набора и место текущего среди них. */
export const sosedi = (): { listy: List[]; mesto: number } => ({ listy: nabory[tek]!.listy, mesto: n });

export function naiti(name: string) {
  for (let i = 0; i < nabory.length; i++) {
    const j = nabory[i]!.listy.findIndex((x) => x.name === name);
    if (j >= 0) return { i, j, nabor: nabory[i]!, x: nabory[i]!.listy[j]! };
  }
  return null;
}

export function otkrytList(i: number, j: number): void {
  tek = i;
  n = j;
  pokazat();
}

/** Показать лист в 2D обычного размера (перед выделением области). */
export function v2d(): void {
  vid = "2d";
  uvelichit(false);
  pokazat();
}

type Kryuki = {
  mozhnoListat: () => boolean;
  priSmene: () => void;
  posleLista: () => void;
  /** Адрес 3D показанной новой версии листа; null — обычный, от листалки. */
  walk3d: (name: string) => string | null;
};

/** Обернуть `shag` / `pokazat` / `plan` листалки. → перерисовать лист без крюков (после смены версии). */
export function obernut(k: Kryuki): () => void {
  const _shag = shag, _pokazat = pokazat, _plan = plan;
  shag = (d) => { if (k.mozhnoListat()) { k.priSmene(); _shag(d); } };
  plan = (nabor, x) => {
    _plan(nabor, x);
    const f = document.getElementById("planbody")!.querySelector("iframe"), a = k.walk3d(x.name);
    if (f && a && f.src !== a) f.src = a;                     // 3D новой версии — тот же просмотрщик, план в адресе
  };
  pokazat = () => { _pokazat(); k.posleLista(); };
  addEventListener("hashchange", () => { k.priSmene(); if (nabory.length) pokazat(); });
  return _pokazat;
}
