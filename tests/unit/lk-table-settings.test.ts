import { readFileSync } from "node:fs";
import path from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  DEFAULT_PAGE_SIZE, KEY_PREFIX, PAGE_SIZES, SETTINGS_VERSION, WRITE_GAP_MS,
  browserStorage, clearAllSettings, clearSettings, createSettingsSaver, defaultSettings, readSettings, sanitize, tableKey, writeSettings,
  type StorageLike, type TableSettings,
} from "@/lib/lk/table-settings";

// Сохранение настроек таблицы (фильтры, сортировка, размер страницы) в localStorage с номером версии схемы — из обзора sup2, строка 10 (задача Z3493).
// Без браузера: «хранилище» — память с журналом вызовов; недоступный localStorage — хранилище, которое бросает.

class Mem implements StorageLike {
  data = new Map<string, string>();
  calls: string[] = [];
  times: number[] = [];                                   // когда (Date.now) была каждая запись
  get length(): number { return this.data.size; }
  key(i: number): string | null { return [...this.data.keys()][i] ?? null; }
  getItem(k: string): string | null { this.calls.push(`get ${k}`); return this.data.get(k) ?? null; }
  setItem(k: string, v: string): void { this.calls.push(`set ${k}`); this.times.push(Date.now()); this.data.set(k, v); }
  removeItem(k: string): void { this.calls.push(`remove ${k}`); this.data.delete(k); }
}
/** Хранилище, где всё бросает (приватный режим / запрет куки / переполнение). */
const broken = (): StorageLike => {
  const boom = (): never => { throw new DOMException("denied", "SecurityError"); };
  return { getItem: boom, setItem: boom, removeItem: boom, key: boom, get length(): number { return boom(); } };
};
const sample = (): TableSettings => ({ filters: { status: ["active", "stopped"], mode: ["live"] }, sort: { id: "createdAt", dir: "desc" }, pageSize: 50 });
const stored = (m: Mem, id = "partners"): unknown => JSON.parse(m.data.get(`${KEY_PREFIX}${id}`) ?? "null");
const OTHER = { theme: "dark", "remlab-lang": "ru", "lk-tablex:partners": "{}", "other-lk-table:partners": "1", session: "abc" };
const withOthers = (m: Mem): Mem => { for (const [k, v] of Object.entries(OTHER)) m.data.set(k, v); return m; };
const othersIntact = (m: Mem): void => { for (const [k, v] of Object.entries(OTHER)) expect(m.data.get(k), k).toBe(v); };

describe("ключ и версия схемы", () => {
  it("ключ — lk-table:<id>, в значении — номер версии схемы и настройки", () => {
    const m = new Mem();
    expect(KEY_PREFIX).toBe("lk-table:");
    expect(tableKey("partners")).toBe("lk-table:partners");
    expect(Number.isInteger(SETTINGS_VERSION) && SETTINGS_VERSION >= 1).toBe(true);
    expect(writeSettings("partners", sample(), { storage: m })).toBe(true);
    expect([...m.data.keys()]).toEqual(["lk-table:partners"]);
    expect(stored(m)).toEqual({ v: SETTINGS_VERSION, s: sample() });
  });

  it("круг «записали — прочитали» возвращает то же; у каждой таблицы свои настройки", () => {
    const m = new Mem();
    writeSettings("partners", sample(), { storage: m });
    writeSettings("scheta", { filters: {}, sort: { id: "no", dir: "asc" }, pageSize: 10 }, { storage: m });
    expect(readSettings("partners", { storage: m })).toEqual(sample());
    expect(readSettings("scheta", { storage: m }).sort).toEqual({ id: "no", dir: "asc" });
    expect(readSettings("zhurnal", { storage: m })).toEqual(defaultSettings());
  });

  it("нет записи — умолчания (фильтров нет, сортировка по умолчанию, 20 на странице); умолчания каждый раз новые, общий объект не портится", () => {
    const m = new Mem();
    const a = readSettings("partners", { storage: m });
    expect(a).toEqual({ filters: {}, sort: null, pageSize: DEFAULT_PAGE_SIZE });
    expect(DEFAULT_PAGE_SIZE).toBe(20);
    a.filters.x = ["1"]; a.pageSize = 100;
    expect(readSettings("partners", { storage: m })).toEqual({ filters: {}, sort: null, pageSize: 20 });
    expect(defaultSettings()).toEqual({ filters: {}, sort: null, pageSize: 20 });
  });
});

describe("другая версия и повреждённые данные — молча сбрасываются", () => {
  it("версия другая (новее, старше, нет, не число) — умолчания, своя запись удалена, чужие ключи целы", () => {
    for (const v of [SETTINGS_VERSION + 1, SETTINGS_VERSION - 1, 0, "1", null, undefined]) {
      const m = withOthers(new Mem());
      m.data.set("lk-table:partners", JSON.stringify({ v, s: sample() }));
      expect(readSettings("partners", { storage: m }), String(v)).toEqual(defaultSettings());
      expect(m.data.has("lk-table:partners"), `${String(v)}: ключ остался`).toBe(false);
      othersIntact(m);
    }
  });

  it("повреждённый JSON и не тот вид значения — умолчания без ошибки, ключ удалён", () => {
    for (const raw of ["{", "", "not json", "null", "[]", '"x"', "123", "true", '{"v":1}', '{"v":1,"s":5}', '{"v":1,"s":null}', '{"v":1,"s":[1]}', "{\"v\":1,\"s\":{\"filters\":"]) {
      const m = withOthers(new Mem());
      m.data.set("lk-table:partners", raw);
      expect(() => readSettings("partners", { storage: m }), raw).not.toThrow();
      expect(readSettings("partners", { storage: m }), raw).toEqual(defaultSettings());
      expect(m.data.has("lk-table:partners"), `${raw}: ключ остался`).toBe(false);
      othersIntact(m);
    }
  });

  it("настройки с лишним и неверным — чинятся по полям: неверное — умолчание, известное — остаётся", () => {
    const m = new Mem();
    m.data.set("lk-table:partners", JSON.stringify({ v: SETTINGS_VERSION, s: { pageSize: 7, sort: { id: "createdAt", dir: "sideways" }, filters: { status: ["active"] }, name: "Иван" } }));
    expect(readSettings("partners", { storage: m })).toEqual({ filters: { status: ["active"] }, sort: null, pageSize: 20 });
    expect(m.data.has("lk-table:partners")).toBe(true);                   // запись годная — не удаляем
  });
});

describe("нет доступа к localStorage (приватный режим) — умолчания, без ошибки", () => {
  it("всё бросает: чтение — умолчания, запись и сброс — false/0, исключений нет", () => {
    const b = broken();
    expect(() => readSettings("partners", { storage: b })).not.toThrow();
    expect(readSettings("partners", { storage: b })).toEqual(defaultSettings());
    expect(writeSettings("partners", sample(), { storage: b })).toBe(false);
    expect(clearSettings("partners", { storage: b })).toBe(false);
    expect(clearAllSettings({ storage: b })).toBe(0);
    const saver = createSettingsSaver("partners", { storage: b });
    expect(() => { saver.save(sample()); saver.flush(); }).not.toThrow();
  });

  it("хранилища нет вовсе (null) и само обращение к window.localStorage бросает — умолчания", () => {
    expect(readSettings("partners", { storage: null })).toEqual(defaultSettings());
    expect(writeSettings("partners", sample(), { storage: null })).toBe(false);
    vi.stubGlobal("localStorage", undefined);
    expect(browserStorage()).toBeNull();
    expect(readSettings("partners")).toEqual(defaultSettings());
    vi.unstubAllGlobals();
    Object.defineProperty(globalThis, "localStorage", { configurable: true, get() { throw new DOMException("denied", "SecurityError"); } });
    try {
      expect(() => browserStorage()).not.toThrow();
      expect(browserStorage()).toBeNull();
      expect(readSettings("partners")).toEqual(defaultSettings());
      expect(writeSettings("partners", sample())).toBe(false);
    } finally {
      Reflect.deleteProperty(globalThis, "localStorage");
    }
  });

  it("читать можно, а писать нельзя (переполнение): чтение работает, запись возвращает false", () => {
    const m = new Mem();
    writeSettings("partners", sample(), { storage: m });
    const full: StorageLike = { getItem: (k) => m.getItem(k), removeItem: (k) => m.removeItem(k), key: (i) => m.key(i), get length() { return m.length; }, setItem: () => { throw new DOMException("quota", "QuotaExceededError"); } };
    expect(readSettings("partners", { storage: full })).toEqual(sample());
    expect(writeSettings("partners", { ...sample(), pageSize: 10 }, { storage: full })).toBe(false);
    expect(readSettings("partners", { storage: full }).pageSize).toBe(50);
  });
});

describe("чужие ключи не трогаются", () => {
  it("запись, чтение негодной записи, сброс одной таблицы и сброс всех — только ключи lk-table:…", () => {
    const m = withOthers(new Mem());
    writeSettings("partners", sample(), { storage: m });
    writeSettings("scheta", sample(), { storage: m });
    m.data.set("lk-table:zhurnal", "{");
    readSettings("zhurnal", { storage: m });
    othersIntact(m);
    expect(clearSettings("partners", { storage: m })).toBe(true);
    expect([...m.data.keys()].filter((k) => k.startsWith(KEY_PREFIX))).toEqual(["lk-table:scheta"]);
    othersIntact(m);
    expect(clearAllSettings({ storage: m })).toBe(1);
    expect([...m.data.keys()].filter((k) => k.startsWith(KEY_PREFIX))).toEqual([]);
    othersIntact(m);
    // журнал вызовов: ни одного обращения к чужому ключу
    expect(m.calls.filter((c) => /theme|remlab-lang|lk-tablex|other-lk-table|session/.test(c))).toEqual([]);
  });

  it("негодный id таблицы не даёт ключа: путь к чужому ключу не собрать, в хранилище ничего не пишется и не читается", () => {
    const m = withOthers(new Mem());
    for (const bad of ["", " ", "Partners", "a b", "../theme", "a:b", "x".repeat(49), "__proto__", "-a", "а", "a\n"]) {
      expect(tableKey(bad), JSON.stringify(bad)).toBeNull();
      expect(writeSettings(bad, sample(), { storage: m }), JSON.stringify(bad)).toBe(false);
      expect(readSettings(bad, { storage: m })).toEqual(defaultSettings());
      expect(clearSettings(bad, { storage: m })).toBe(false);
    }
    expect(m.calls).toEqual([]);
    othersIntact(m);
    expect(tableKey("partners-2_x")).toBe("lk-table:partners-2_x");
  });
});

describe("хранятся только id — ни телефонов, ни имён", () => {
  it("телефоны, имена и почта в значениях фильтров отбрасываются, лишние поля не сохраняются", () => {
    const m = new Mem();
    const dirty = {
      filters: { status: ["active", "+7 900 123-45-67", "79001234567", "Иван Петров", "ivan@example.com", "ООО Ромашка", "stopped"], owner: ["Анна"], "имя": ["x"] },
      sort: { id: "createdAt", dir: "desc" }, pageSize: 20, name: "Иван", phone: "+79001234567", email: "a@b.c", staff: [{ name: "Анна", phone: "+7" }],
    } as unknown as TableSettings;
    expect(writeSettings("partners", dirty, { storage: m })).toBe(true);
    expect(stored(m)).toEqual({ v: SETTINGS_VERSION, s: { filters: { status: ["active", "stopped"] }, sort: { id: "createdAt", dir: "desc" }, pageSize: 20 } });
    const raw = m.data.get("lk-table:partners") ?? "";
    for (const bad of ["+7", "79001234567", "Иван", "Петров", "@", "Ромашка", "Анна", "phone", "email", "name"]) expect(raw, bad).not.toContain(bad);
  });

  it("то, что уже лежит в хранилище от старой/чужой записи, при чтении чистится так же", () => {
    const m = new Mem();
    m.data.set("lk-table:partners", JSON.stringify({ v: SETTINGS_VERSION, s: { filters: { q: ["Иван Петров", "+79001234567", "ok_1"] }, sort: null, pageSize: 20 } }));
    expect(readSettings("partners", { storage: m }).filters).toEqual({ q: ["ok_1"] });
  });

  it("схема экрана: значения только из списка; неизвестные фильтры и колонки отбрасываются; «constructor» из прототипа — не фильтр", () => {
    const schema = { filters: { status: ["active", "stopped"], mode: null }, sorts: ["createdAt", "name"] };
    const got = sanitize({ filters: { status: ["active", "weird"], mode: ["live", "anything"], unknown: ["a"], constructor: ["a"] }, sort: { id: "balance", dir: "asc" } }, schema);
    expect(got).toEqual({ filters: { status: ["active"], mode: ["live", "anything"] }, sort: null, pageSize: 20 });
    expect(sanitize({ sort: { id: "name", dir: "asc" } }, schema).sort).toEqual({ id: "name", dir: "asc" });
  });

  it("пределы: не больше 10 фильтров и 20 значений в каждом, без повторов; размер страницы — только из списка", () => {
    const filters: Record<string, string[]> = {};
    for (let i = 0; i < 15; i++) filters[`f${i}`] = ["a"];
    expect(Object.keys(sanitize({ filters }).filters)).toHaveLength(10);
    const many = Array.from({ length: 30 }, (_, i) => `v${i}`);
    expect(sanitize({ filters: { f: [...many, ...many] } }).filters.f).toHaveLength(20);
    expect(sanitize({ filters: { f: ["a", "a", "b", "a"] } }).filters.f).toEqual(["a", "b"]);
    expect([...PAGE_SIZES]).toEqual([10, 20, 50, 100]);
    for (const ok of PAGE_SIZES) expect(sanitize({ pageSize: ok }).pageSize).toBe(ok);
    for (const bad of [0, 7, 25, 1000, -20, 20.5, "20", null, NaN]) expect(sanitize({ pageSize: bad }).pageSize, String(bad)).toBe(20);
  });

  it("слишком длинная запись не пишется (в localStorage не раздуваем)", () => {
    const m = new Mem();
    const big: TableSettings = { filters: {}, sort: null, pageSize: 20 };
    for (let i = 0; i < 10; i++) big.filters[`filter${i}`] = Array.from({ length: 20 }, (_, j) => `value_${i}_${j}_xxxxxxxxxxxxxxxxxxxxxxxx`);
    expect(writeSettings("partners", big, { storage: m })).toBe(false);
    expect(m.data.size).toBe(0);
  });
});

describe("запись не чаще раза в 300 мс", () => {
  beforeEach(() => { vi.useFakeTimers(); vi.setSystemTime(new Date("2027-01-01T10:00:00Z")); });
  afterEach(() => { vi.useRealTimers(); });
  const at = (s: number): TableSettings => ({ filters: {}, sort: null, pageSize: ([10, 20, 50, 100][s % 4] as number) });
  const writes = (m: Mem): number => m.calls.filter((c) => c.startsWith("set ")).length;

  it("пауза — 300 мс; первая запись сразу", () => {
    expect(WRITE_GAP_MS).toBe(300);
    const m = new Mem();
    const saver = createSettingsSaver("partners", { storage: m });
    saver.save(at(0));
    expect(writes(m)).toBe(1);
    expect((stored(m) as { s: TableSettings }).s.pageSize).toBe(10);
  });

  it("частые сохранения внутри паузы складываются в одну запись с ПОСЛЕДНИМ значением, не раньше чем через 300 мс от прошлой", () => {
    const m = new Mem();
    const saver = createSettingsSaver("partners", { storage: m });
    saver.save(at(0));                                   // t=0: пишет сразу
    vi.advanceTimersByTime(100); saver.save(at(1));      // t=100
    vi.advanceTimersByTime(100); saver.save(at(2));      // t=200
    expect(writes(m)).toBe(1);
    vi.advanceTimersByTime(99);                          // t=299
    expect(writes(m)).toBe(1);
    vi.advanceTimersByTime(1);                           // t=300
    expect(writes(m)).toBe(2);
    expect((stored(m) as { s: TableSettings }).s.pageSize).toBe(50);   // at(2)
    expect(m.times[1]! - m.times[0]!).toBe(WRITE_GAP_MS);
    vi.advanceTimersByTime(5000);
    expect(writes(m)).toBe(2);                           // больше ничего не пишется
  });

  it("поток из 50 нажатий каждые 20 мс (1 секунда): между любыми двумя записями ≥ 300 мс, записей не больше 5 (а не 50), последнее значение не потеряно", () => {
    const m = new Mem();
    const saver = createSettingsSaver("partners", { storage: m });
    for (let i = 0; i < 50; i++) { saver.save(at(i)); vi.advanceTimersByTime(20); }
    vi.advanceTimersByTime(1000);
    for (let i = 1; i < m.times.length; i++) expect(m.times[i]! - m.times[i - 1]!, `запись ${i}`).toBeGreaterThanOrEqual(WRITE_GAP_MS);
    expect(writes(m)).toBeLessThanOrEqual(5);
    expect(writes(m)).toBeGreaterThanOrEqual(3);
    expect((stored(m) as { s: TableSettings }).s.pageSize).toBe(at(49).pageSize);   // последнее значение не потеряно
  });

  it("после паузы ≥ 300 мс новое сохранение снова пишет сразу", () => {
    const m = new Mem();
    const saver = createSettingsSaver("partners", { storage: m });
    saver.save(at(0));
    vi.advanceTimersByTime(300);
    saver.save(at(1));
    expect(writes(m)).toBe(2);
  });

  it("flush() пишет отложенное сразу (уход со страницы), cancel() отменяет; ни то ни другое ничего не пишет, если откладывать нечего", () => {
    const m = new Mem();
    const saver = createSettingsSaver("partners", { storage: m });
    saver.save(at(0));
    saver.save(at(2));
    saver.flush();
    expect(writes(m)).toBe(2);
    expect((stored(m) as { s: TableSettings }).s.pageSize).toBe(50);
    saver.flush();
    vi.advanceTimersByTime(1000);
    expect(writes(m)).toBe(2);
    saver.save(at(1));                                   // пауза давно прошла — пишет сразу
    expect(writes(m)).toBe(3);
    saver.save(at(3));                                   // внутри новой паузы — отложено
    saver.cancel();
    vi.advanceTimersByTime(1000);
    expect(writes(m)).toBe(3);
    expect((stored(m) as { s: TableSettings }).s.pageSize).toBe(20);   // at(1); отменённое at(3) не записано
  });

  it("у каждой таблицы свой счётчик паузы: запись одной не откладывает другую", () => {
    const m = new Mem();
    const a = createSettingsSaver("partners", { storage: m });
    const b = createSettingsSaver("scheta", { storage: m });
    a.save(at(0)); b.save(at(1));
    expect(writes(m)).toBe(2);
  });
});

describe("исходник", () => {
  it("чистые функции: без React, сервера и библиотек таблиц (TanStack не подключаем)", () => {
    const src = readFileSync(path.join(process.cwd(), "lib/lk/table-settings.ts"), "utf8");
    const imports = src.split("\n").filter((l) => /^\s*import\s|\brequire\(/.test(l));
    expect(imports).toEqual([]);
    expect(src.toLowerCase()).not.toMatch(/from\s+["'](?:@tanstack|react|next)/);
  });
});
