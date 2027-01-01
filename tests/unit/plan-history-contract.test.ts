import { describe, expect, it } from "vitest";
import { CHANNELS } from "@/lib/usage/events";
import { HISTORY_CHANNELS, NOTE_MAX, VERSION_MAX, compareHistory, dedupeHistory, latestVersion, parseHistoryRecord, planHistoryRecord, type PlanHistoryRecord } from "@/contracts/plan-history";

// Z4100 (№1031): единая запись истории планировки — форма и чистые правила. Без БД.

const base: PlanHistoryRecord = { eventId: "ev-1", jobId: "job-1", event: "rebuild.done", author: { kind: "system" }, channel: "system", at: "2027-01-01T12:00:00Z", version: 2 };
const rec = (p: Partial<PlanHistoryRecord> = {}): PlanHistoryRecord => ({ ...base, ...p });

describe("planHistoryRecord: форма записи", () => {
  it("каналы совпадают с закрытым списком событий использования", () => {
    expect([...HISTORY_CHANNELS].sort()).toEqual([...CHANNELS].sort());
  });
  it("полная запись: автор, канал, время, причина и версия проходят", () => {
    const r = parseHistoryRecord(rec({ author: { kind: "staff", staffId: 7 }, channel: "lk", reason: "owner_edit", note: "поправила стену", version: 0 }));
    expect(r).toEqual({ ok: true, record: expect.objectContaining({ author: { kind: "staff", staffId: 7 }, channel: "lk", reason: "owner_edit", version: 0 }) });
  });
  it("причины может не быть", () => {
    expect(parseHistoryRecord(base).ok).toBe(true);
  });
  it.each([
    ["нет автора", { author: undefined }],
    ["нет канала", { channel: undefined }],
    ["нет времени", { at: undefined }],
    ["нет версии", { version: undefined }],
    ["нет номера события", { eventId: undefined }],
    ["нет задания", { jobId: undefined }],
  ])("%s → отказ", (_n, patch) => {
    expect(parseHistoryRecord({ ...base, ...patch }).ok).toBe(false);
  });
  it.each([
    ["чужой канал", { channel: "sms" }],
    ["время без пояса", { at: "2027-01-01T12:00:00" }],
    ["время не время", { at: "вчера" }],
    ["версия дробная", { version: 1.5 }],
    ["версия отрицательная", { version: -1 }],
    ["версия больше потолка", { version: VERSION_MAX + 1 }],
    ["имя события без группы", { event: "done" }],
    ["имя события с заглавной", { event: "Rebuild.done" }],
    ["причина с пробелом", { reason: "owner edit" }],
    ["причина пустая", { reason: "" }],
    ["заметка длиннее потолка", { note: "я".repeat(NOTE_MAX + 1) }],
    ["номер события с пробелом", { eventId: "ev 1" }],
    ["лишнее поле", { secret: "x" }],
  ])("%s → отказ", (_n, patch) => {
    expect(parseHistoryRecord({ ...base, ...patch }).ok).toBe(false);
  });
  it("время: доли секунды до миллисекунд — можно, длиннее — нет; дата-не-дата и смещения — нет", () => {
    for (const at of ["2027-01-01T12:00:00Z", "2027-01-01T12:00:00.5Z", "2027-01-01T12:00:00.123Z", "2028-02-29T00:00:00Z"]) expect(parseHistoryRecord({ ...base, at }).ok, at).toBe(true);
    for (const at of ["2027-01-01T12:00:00.1234Z", "2027-02-30T00:00:00Z", "2027-01-01T24:00:00Z", "2027-01-01T12:00:00+00:00", "2027-01-01T12:00:00z"]) expect(parseHistoryRecord({ ...base, at }).ok, at).toBe(false);
  });
  it("границы длины: номера 64 — можно, 65 — нет; причина 40 — можно, 41 — нет; версия не число — нет", () => {
    expect(parseHistoryRecord({ ...base, eventId: "e".repeat(64), jobId: "j".repeat(64), reason: "r".repeat(40) }).ok).toBe(true);
    expect(parseHistoryRecord({ ...base, eventId: "e".repeat(65) }).ok).toBe(false);
    expect(parseHistoryRecord({ ...base, jobId: "j".repeat(65) }).ok).toBe(false);
    expect(parseHistoryRecord({ ...base, reason: "r".repeat(41) }).ok).toBe(false);
    for (const version of [Number.NaN, Number.POSITIVE_INFINITY, "2"]) expect(parseHistoryRecord({ ...base, version }).ok).toBe(false);
  });
  it("заметка ровно в потолок проходит", () => {
    expect(parseHistoryRecord({ ...base, note: "я".repeat(NOTE_MAX) }).ok).toBe(true);
  });
  it("автор-сотрудник без номера или с нулевым — отказ; у остальных авторов лишнего поля нет", () => {
    expect(parseHistoryRecord({ ...base, author: { kind: "staff" } }).ok).toBe(false);
    expect(parseHistoryRecord({ ...base, author: { kind: "staff", staffId: 0 } }).ok).toBe(false);
    expect(parseHistoryRecord({ ...base, author: { kind: "api", staffId: 3 } }).ok).toBe(false);
    expect(parseHistoryRecord({ ...base, author: { kind: "robot" } }).ok).toBe(false);
    for (const kind of ["api", "buyer", "admin", "system"]) expect(parseHistoryRecord({ ...base, author: { kind } }).ok).toBe(true);
  });
  it("отказ называет поле: путь в тексте", () => {
    const r = parseHistoryRecord({ ...base, channel: "sms" });
    expect(r.ok).toBe(false);
    expect(r.ok ? "" : r.error).toMatch(/^channel:/);
    expect(parseHistoryRecord(null)).toMatchObject({ ok: false });
  });
  it("схема строгая: не меняет данные и не пропускает лишнее", () => {
    expect(planHistoryRecord.parse(base)).toEqual(base);
  });
});

describe("порядок и повторы", () => {
  const a = rec({ eventId: "a", at: "2027-01-01T10:00:00Z", version: 0 });
  const b = rec({ eventId: "b", at: "2027-01-01T11:00:00Z", version: 1 });
  const c = rec({ eventId: "c", at: "2027-01-01T11:00:00Z", version: 2 });
  const d = rec({ eventId: "d", at: "2027-01-01T11:00:00Z", version: 2 });

  it("порядок: время, потом версия, потом номер события — при любом порядке прихода", () => {
    const want = ["a", "b", "c", "d"];
    for (const perm of [[a, b, c, d], [d, c, b, a], [c, a, d, b], [b, d, a, c]]) expect(dedupeHistory(perm).map((r) => r.eventId)).toEqual(want);
  });
  it("время сравнивается как время, не как строка: разные записи одного момента — по версии", () => {
    const x = rec({ eventId: "x", at: "2027-01-01T09:59:59Z", version: 5 });
    const y = rec({ eventId: "y", at: "2027-01-01T10:00:00Z", version: 1 });
    expect(compareHistory(x, y)).toBeLessThan(0);
    expect(compareHistory(y, x)).toBeGreaterThan(0);
    expect(compareHistory(x, x)).toBe(0);
  });
  it("версия важнее номера события: при одном времени раньше идёт меньшая версия, даже если её номер по алфавиту позже", () => {
    const v1 = rec({ eventId: "zz", version: 1 });
    const v2 = rec({ eventId: "aa", version: 2 });
    expect(dedupeHistory([v2, v1]).map((r) => r.eventId)).toEqual(["zz", "aa"]);
    expect(compareHistory(v1, v2)).toBeLessThan(0);
  });
  it("доли секунды: 12:00:00Z раньше 12:00:00.500Z (сравнение по времени, не по строке)", () => {
    const whole = rec({ eventId: "w", at: "2027-01-01T12:00:00Z" });
    const half = rec({ eventId: "h", at: "2027-01-01T12:00:00.500Z" });
    expect(parseHistoryRecord(half).ok).toBe(true);
    expect(dedupeHistory([half, whole]).map((r) => r.eventId)).toEqual(["w", "h"]);
  });
  it("при одном времени и версии записи идут по заданию, потом по номеру события", () => {
    const j1 = rec({ jobId: "job-1", eventId: "b" });
    const j2 = rec({ jobId: "job-2", eventId: "a" });
    expect(dedupeHistory([j2, j1]).map((r) => r.jobId)).toEqual(["job-1", "job-2"]);
    expect(compareHistory(j1, j2)).toBeLessThan(0);
  });
  it("повтор события с тем же номером в историю не входит (даже если различается только заметка, итог не зависит от порядка прихода)", () => {
    const first = rec({ eventId: "dup", note: "первая" });
    const again = rec({ eventId: "dup", note: "вторая" });
    const other = rec({ eventId: "other", at: "2027-01-01T13:00:00Z" });
    const out = dedupeHistory([first, again, other]);
    expect(out.map((r) => r.eventId)).toEqual(["dup", "other"]);
    expect(dedupeHistory([again, first, other])).toEqual(out);
  });
  it("разные события с одним временем и версией не склеиваются", () => {
    expect(dedupeHistory([rec({ eventId: "p" }), rec({ eventId: "q" })]).length).toBe(2);
  });
  it("исходный массив не меняется; пустой даёт пустой", () => {
    const src = [b, a];
    dedupeHistory(src);
    expect(src.map((r) => r.eventId)).toEqual(["b", "a"]);
    expect(dedupeHistory([])).toEqual([]);
  });
  it("последняя версия — наибольшая, не последняя по времени; пусто — null", () => {
    expect(latestVersion([rec({ version: 3, at: "2027-01-01T09:00:00Z" }), rec({ eventId: "z", version: 1, at: "2027-01-01T15:00:00Z" })], "job-1")).toBe(3);
    expect(latestVersion([rec({ version: 0 })], "job-1")).toBe(0);
    expect(latestVersion([], "job-1")).toBeNull();
  });
  it("последняя версия считается по одному заданию: чужие записи не в счёт; записей задания нет — null", () => {
    const list = [rec({ jobId: "job-1", version: 2 }), rec({ jobId: "job-2", eventId: "o", version: 9 })];
    expect(latestVersion(list, "job-1")).toBe(2);
    expect(latestVersion(list, "job-2")).toBe(9);
    expect(latestVersion(list, "job-3")).toBeNull();
  });
  it("последняя версия на очень длинной истории не падает", () => {
    const big = Array.from({ length: 300_000 }, (_, i) => rec({ eventId: `e${i}`, version: i % 1000 }));
    expect(latestVersion(big, "job-1")).toBe(999);
  });
  it("одинаковый номер события у РАЗНЫХ заданий — две записи, не одна", () => {
    const out = dedupeHistory([rec({ jobId: "job-1", eventId: "same" }), rec({ jobId: "job-2", eventId: "same" })]);
    expect(out.map((r) => r.jobId)).toEqual(["job-1", "job-2"]);
  });
  it("повторы с разным содержимым: итог не зависит от порядка прихода (остаётся более ранняя по порядку истории)", () => {
    const early = rec({ eventId: "dup", at: "2027-01-01T10:00:00Z", note: "ранняя" });
    const late = rec({ eventId: "dup", at: "2027-01-01T11:00:00Z", note: "поздняя" });
    expect(dedupeHistory([early, late])).toEqual([early]);
    expect(dedupeHistory([late, early])).toEqual([early]);
  });
  it("повторная обработка ничего не меняет: dedupe(dedupe(x)) = dedupe(x)", () => {
    const x = [rec({ eventId: "b", version: 1 }), rec({ eventId: "a", version: 0 }), rec({ eventId: "b", version: 1 }), rec({ eventId: "c", at: "2027-01-02T00:00:00Z" })];
    expect(dedupeHistory(dedupeHistory(x))).toEqual(dedupeHistory(x));
  });
  it("порядок — настоящий порядок: антисимметрия и транзитивность на перемешанном наборе", () => {
    const set = [0, 1, 2].flatMap((t) => [0, 1].flatMap((v) => ["a", "b"].map((e) => rec({ eventId: `${e}${t}${v}`, at: `2027-01-01T1${t}:00:00Z`, version: v }))));
    for (const x of set) for (const y of set) expect(Math.sign(compareHistory(x, y)) + Math.sign(compareHistory(y, x))).toBe(0);
    const sorted = [...set].reverse().sort(compareHistory);
    for (let i = 1; i < sorted.length; i++) expect(compareHistory(sorted[i - 1]!, sorted[i]!)).toBeLessThanOrEqual(0);
    expect(dedupeHistory([...set].reverse())).toEqual(dedupeHistory(set));
  });
});
