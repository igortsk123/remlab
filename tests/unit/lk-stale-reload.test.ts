import { describe, expect, it } from "vitest";
import { STALE_GAP_MS, STALE_HEADER, STALE_KEY, STALE_TEXT, claimReload, isStaleAction, mayReload, parseLast, type StaleStore } from "@/lib/lk/stale-reload";
import { TEKSTY } from "@/lib/lk/api-proverka-teksty";

// Z3492: «страница устарела после выкладки» — одна автоматическая перезагрузка вкладки, повтор не раньше чем через 60 секунд. Чистые функции, без окна и сети.

const NOW = 1_800_000_000_000;
const res = (status: number, header: string | null) => ({ status, headers: { get: (n: string) => (n.toLowerCase() === STALE_HEADER && header !== null ? header : null) } });
const memory = (init: Record<string, string> = {}): StaleStore & { data: Record<string, string> } => {
  const data = { ...init };
  return { data, getItem: (k) => (k in data ? data[k]! : null), setItem: (k, v) => { data[k] = v; } };
};

describe("mayReload: когда вкладке можно обновиться сама", () => {
  it("первый раз (в хранилище пусто) — можно", () => {
    expect(mayReload(NOW, null)).toBe(true);
    expect(mayReload(NOW, undefined)).toBe(true);
  });
  it("через 59 секунд после прошлой — нельзя", () => {
    expect(mayReload(NOW, String(NOW - 59_000))).toBe(false);
  });
  it("ровно через 60 секунд — можно (граница включается)", () => {
    expect(mayReload(NOW, String(NOW - STALE_GAP_MS))).toBe(true);
    expect(mayReload(NOW, String(NOW - STALE_GAP_MS + 1))).toBe(false);
  });
  it("через 61 секунду и больше — можно", () => {
    expect(mayReload(NOW, String(NOW - 61_000))).toBe(true);
    expect(mayReload(NOW, String(NOW - 3_600_000))).toBe(true);
  });
  it("только что (0 мс) — нельзя", () => {
    expect(mayReload(NOW, String(NOW))).toBe(false);
  });
  it("время другого вида: числом, с пробелами, очень давнее — читается так же", () => {
    expect(mayReload(NOW, NOW - 10_000)).toBe(false);
    expect(mayReload(NOW, NOW - 70_000)).toBe(true);
    expect(mayReload(NOW, `  ${NOW - 10_000} `)).toBe(false);
    expect(mayReload(NOW, "1")).toBe(true);
  });
  it("пустое хранилище: пустая строка и пробелы — как «не было»", () => {
    expect(mayReload(NOW, "")).toBe(true);
    expect(mayReload(NOW, "   ")).toBe(true);
  });
  it("повреждённое значение (не число, ноль, минус, бесконечность, NaN) — как «не было»: можно", () => {
    for (const bad of ["abc", "12abc", "NaN", "Infinity", "-Infinity", "-5", "0", "{}", "null", "1e999"]) expect([bad, mayReload(NOW, bad)]).toEqual([bad, true]);
    expect(parseLast("abc")).toBeNull();
    expect(parseLast(`${NOW}`)).toBe(NOW);
  });
  it("запись из будущего (часы вернули назад) — можно, а не «ждать до часов»", () => {
    expect(mayReload(NOW, String(NOW + 5 * 60_000))).toBe(true);
  });
});

describe("isStaleAction: «сервер не знает такое действие»", () => {
  it("404 с заголовком x-nextjs-action-not-found — да", () => {
    expect(isStaleAction(res(404, "1"))).toBe(true);
  });
  it("обычный 404 (нет такой страницы) без заголовка — нет", () => {
    expect(isStaleAction(res(404, null))).toBe(false);
  });
  it("заголовок при другом статусе (200, 500, 401) — нет", () => {
    for (const s of [200, 401, 403, 500, 503]) expect([s, isStaleAction(res(s, "1"))]).toEqual([s, false]);
  });
});

describe("claimReload: решение и запись вместе", () => {
  it("первый раз — да и время записано; сразу же второй — нет и запись не трогается", () => {
    const st = memory();
    expect(claimReload(st, NOW)).toBe(true);
    expect(st.data[STALE_KEY]).toBe(String(NOW));
    expect(claimReload(st, NOW + 59_000)).toBe(false);
    expect(st.data[STALE_KEY]).toBe(String(NOW));
    expect(claimReload(st, NOW + 61_000)).toBe(true);
    expect(st.data[STALE_KEY]).toBe(String(NOW + 61_000));
  });
  it("повреждённая запись заменяется настоящим временем", () => {
    const st = memory({ [STALE_KEY]: "ерунда" });
    expect(claimReload(st, NOW)).toBe(true);
    expect(st.data[STALE_KEY]).toBe(String(NOW));
  });
  it("хранилище недоступно (чтение или запись падают) — не перезагружаем, без защиты от цикла нельзя", () => {
    const noRead: StaleStore = { getItem: () => { throw new Error("denied"); }, setItem: () => undefined };
    const noWrite: StaleStore = { getItem: () => null, setItem: () => { throw new Error("quota"); } };
    expect(claimReload(noRead, NOW)).toBe(false);
    expect(claimReload(noWrite, NOW)).toBe(false);
  });
});

describe("ключ, срок и тексты", () => {
  it("ключ и срок — как в задании", () => {
    expect(STALE_KEY).toBe("lk-stale-reload");
    expect(STALE_GAP_MS).toBe(60_000);
    expect(STALE_HEADER).toBe("x-nextjs-action-not-found");
  });
  it("текст про новую версию есть на русском и английском и отличается от «Нет связи»", () => {
    expect(STALE_TEXT.ru).toBe("Вышла новая версия кабинета, страница обновится");
    expect(STALE_TEXT.en).toMatch(/new version/i);
    for (const l of ["ru", "en"] as const) {
      expect(STALE_TEXT[l].length).toBeGreaterThan(10);
      expect(STALE_TEXT[l]).not.toBe(TEKSTY["err.network"][l]);
    }
    expect(STALE_TEXT.ru).not.toMatch(/нет связи/i);
    expect(STALE_TEXT.en).not.toMatch(/no connection/i);
  });
});
