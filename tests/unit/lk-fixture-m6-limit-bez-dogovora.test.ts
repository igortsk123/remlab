import { describe, expect, it } from "vitest";
import { lowAtOf, stateOf, total14 } from "@/lib/lk/limit-view";
import { LIMIT_BEZ_DOGOVORA_DNI, LIMIT_BEZ_DOGOVORA_VHOD, LIMIT_BEZ_DOGOVORA_VID, MAKET_BANNER, limitBezDogovoraView } from "./fixtures/lk/m6/limit-bez-dogovora";

// Z3337 (план Астры № 571, M6 limit-bez-dogovora): данные состояния «Лимит · без договора» собираются из известных входных, вид предсказуем.
// Ответ LIMIT_BEZ_DOGOVORA_VID записан отдельно, по макету и по тому, что отдаёт сервер пустому партнёру, — не выводится из кода.

const clone = <T,>(x: T): T => structuredClone(x);
const with_ = (p: Partial<typeof LIMIT_BEZ_DOGOVORA_VHOD>) => ({ ...clone(LIMIT_BEZ_DOGOVORA_VHOD), ...p });

describe("limit-bez-dogovora: вход → вид", () => {
  it("вид входа = ответ по макету, строка в строку", () => {
    expect(limitBezDogovoraView(LIMIT_BEZ_DOGOVORA_VHOD)).toEqual(LIMIT_BEZ_DOGOVORA_VID);
  });

  it("чистая: тот же вход — тот же вид, вход не меняется", () => {
    const before = clone(LIMIT_BEZ_DOGOVORA_VHOD);
    expect(limitBezDogovoraView(LIMIT_BEZ_DOGOVORA_VHOD)).toEqual(limitBezDogovoraView(LIMIT_BEZ_DOGOVORA_VHOD));
    expect(LIMIT_BEZ_DOGOVORA_VHOD).toEqual(before);
  });

  it("вход согласован сам с собой: пакета и пополнений нет, 14 дней без расхода, порог письма — минимум 1, договора нет", () => {
    const d = LIMIT_BEZ_DOGOVORA_VHOD;
    expect([d.size, d.remaining, d.lastTopup, d.burned]).toEqual([0, 0, 0, 0]);
    expect(d.packages).toEqual([]);
    expect(d.nearest).toBeNull();
    expect(d.issuedAt).toBeNull();
    expect(d.request).toBeNull();
    expect(d.state).toBe(stateOf(d.remaining, d.lastTopup));
    expect(d.lowAt).toBe(lowAtOf(d.lastTopup));
    expect(d.lowAt).toBe(1);
    expect(d.days).toBe(LIMIT_BEZ_DOGOVORA_DNI);
    expect(d.days).toHaveLength(14);
    expect(new Set(d.days.map((x) => x.day)).size).toBe(14);
    expect(d.days[0]!.day).toBe("2026-12-17");
    expect(d.days.at(-1)!.day).toBe("2026-12-30");
    expect(total14(d.days)).toBe(0);
    expect(d.needContract).toBe(true);
  });

  it("без секретов и настоящих людей: условное имя, реквизитов и адресов нет", () => {
    const s = JSON.stringify(LIMIT_BEZ_DOGOVORA_VHOD);
    expect(LIMIT_BEZ_DOGOVORA_VHOD.name).toBe("Условный партнёр");
    expect(LIMIT_BEZ_DOGOVORA_VHOD.buyer).toEqual({ name: "", inn: "", kpp: "" });
    expect(s).not.toMatch(/@|https?:|\+7|\b\d{10,12}\b|token|secret|password/i);
  });

  it("известное расхождение с макетом (находка Z3337): у пустого партнёра сервер отдаёт «exhausted» — экран рисует красную полосу, в макете полосы нет", () => {
    const v = limitBezDogovoraView(LIMIT_BEZ_DOGOVORA_VHOD);
    expect(v.banner).toBe("exhausted");
    expect(MAKET_BANNER).toBe("none");
    expect(v.banner).not.toBe(MAKET_BANNER);
  });
});

describe("limit-bez-dogovora: тест отличает правильное от неправильного (на копиях входа)", () => {
  it("договор есть — «Пополнить» доступна, подписи про договор нет, цены активны; остальное то же", () => {
    const v = limitBezDogovoraView(with_({ needContract: false }));
    expect(v).toMatchObject({ popolnitNelzya: false, podpis: null, cenyNeaktivny: false, pusto: true });
    expect(v).not.toEqual(LIMIT_BEZ_DOGOVORA_VID);
  });

  it("пакет выдан (10, осталось 7), договора всё ещё нет — «Пополнить» неактивна, но цифры и полоса есть, «пусто» снято, полосы-предупреждения нет", () => {
    const v = limitBezDogovoraView(with_({ size: 10, remaining: 7, lastTopup: 10, state: "active", issuedAt: "2026-12-22T09:00:00.000Z", pack: "paid" }));
    expect(v).toMatchObject({ pusto: false, popolnitNelzya: true, big: "7", of: "10", bar: 70, state: "active", banner: "none", issued: "22 дек" });
  });

  it("пакет выдан и израсходован (10, осталось 0) — это не «ещё не выданы»: пусто считается по размеру, не по остатку", () => {
    const v = limitBezDogovoraView(with_({ size: 10, remaining: 0, lastTopup: 10, pack: "paid", issuedAt: "2026-12-22T09:00:00.000Z" }));
    expect(v).toMatchObject({ pusto: false, big: "0", of: "10", bar: 0, banner: "exhausted" });
  });

  it("расход по дням меняет итог и «Сегодня»: они берутся из входа, а не записаны в вид", () => {
    const dni = clone(LIMIT_BEZ_DOGOVORA_DNI);
    dni[13]!.n = 4;
    dni[0]!.n = 2;
    const v = limitBezDogovoraView(with_({ days: dni }));
    expect(v.days).toMatchObject({ total: "6", today: "Сегодня · 4", first: "17 дек" });
    expect(v.days.heights[13]).toBe(1);
    expect(v.days.heights[0]).toBe(0.5);
  });

  it("порог письма: после пополнения 100 — «осталось 15 и меньше» (не «1»)", () => {
    expect(limitBezDogovoraView(with_({ size: 100, remaining: 100, lastTopup: 100 })).legendLow).toBe("осталось 15 и меньше");
  });

  it("подпись про договор — та самая фраза макета, слово в слово", () => {
    expect(limitBezDogovoraView(LIMIT_BEZ_DOGOVORA_VHOD).podpis).toBe("Счёт выставим после договора — обратитесь к менеджеру.");
  });
});
