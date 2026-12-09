// «Доработать»: мелочи для элементов страницы.

type Attr = Record<string, string | number | boolean | null | undefined | (() => void)>;

export function el<K extends keyof HTMLElementTagNameMap>(tag: K, attr: Attr = {}, ...deti: (Node | string | null | undefined | false)[]): HTMLElementTagNameMap[K] {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attr)) {
    if (typeof v === "function") e.addEventListener("click", v);
    else if (v !== false && v != null) e.setAttribute(k, v === true ? "" : String(v));
  }
  e.append(...deti.filter((x): x is Node | string => !!x));
  return e;
}

export const knopka = (text: string, on: () => void, attr: Attr = {}): HTMLButtonElement => el("button", { type: "button", ...attr, on }, text);
export const byId = (id: string): HTMLElement => document.getElementById(id)!;
export const kogda = (iso: string): string =>
  new Date(iso).toLocaleString("ru-RU", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }).replace(",", "");

export const LIMIT_TEKST = {
  limit_day: "На сегодня доработок больше нет, попробуйте завтра",
  limit_hour: "За этот час доработок больше нет, попробуйте позже",
} as const;
