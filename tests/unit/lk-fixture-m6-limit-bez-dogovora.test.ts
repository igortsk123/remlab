import { describe, expect, it } from "vitest";
import { lowAtOf, stateOf, total14, type PackageLeft } from "@/lib/lk/limit-view";
import { LIMIT_BEZ_DOGOVORA_DNI, LIMIT_BEZ_DOGOVORA_VHOD, LIMIT_BEZ_DOGOVORA_VID, MAKET_BANNER, MAKET_PAKET_NAME, limitBezDogovoraView } from "./fixtures/lk/m6/limit-bez-dogovora";

// Z3337 (план Астры № 571, M6 limit-bez-dogovora): данные состояния «Лимит · без договора» собираются из известных входных, вид предсказуем.
// Ответ LIMIT_BEZ_DOGOVORA_VID записан отдельно, по макету и по тому, что отдаёт сервер пустому партнёру, — не выводится из кода.
// Круг 2 (вердикт r17): добавлены ветки экрана, которые первый круг не трогал — полоса «мало», «Пакеты по очереди», срок сгорания, порог письма при разных размере и пополнении,
// слово «Тестовый»/«Платный» и строка «Планировки ещё не выданы». Все ожидаемые строки выписаны по тексту `components/lk/LimitView.tsx`, не выводом кода.

const clone = <T,>(x: T): T => structuredClone(x);
const with_ = (p: Partial<typeof LIMIT_BEZ_DOGOVORA_VHOD>) => ({ ...clone(LIMIT_BEZ_DOGOVORA_VHOD), ...p });
const pk = (o: Partial<PackageLeft>): PackageLeft => ({ id: 1, kind: "paid", qty: 10, price: null, at: "2026-12-22T09:00:00.000Z", left: 10, expiresAt: "2027-12-22T09:00:00.000Z", burned: 0, ...o });
/** Пакет выдан 22 дек: 10 планировок, без договора. */
const VYDAN = { size: 10, remaining: 7, lastTopup: 10, pack: "paid", issuedAt: "2026-12-22T09:00:00.000Z" } as const;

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

  it("известное расхождение с макетом (находка 1): у пустого партнёра сервер отдаёт «exhausted» — экран рисует красную полосу, в макете полосы нет", () => {
    const v = limitBezDogovoraView(LIMIT_BEZ_DOGOVORA_VHOD);
    expect(v.banner).toBe("exhausted");
    expect(MAKET_BANNER).toBe("none");
    expect(v.banner).not.toBe(MAKET_BANNER);
  });

  it("известное расхождение с макетом (находка 2): пакет без пополнений сервер зовёт «Тестовый», в макете — «Платный»; «Планировки ещё не выданы.» — слово в слово как в макете", () => {
    const v = limitBezDogovoraView(LIMIT_BEZ_DOGOVORA_VHOD);
    expect(v.paketName).toBe("Тестовый");
    expect(MAKET_PAKET_NAME).toBe("Платный");
    expect(v.paketName).not.toBe(MAKET_PAKET_NAME);
    expect(limitBezDogovoraView(with_({ pack: "paid" })).paketName).toBe("Платный");
    expect(v.pustoText).toBe("Планировки ещё не выданы.");
  });
});

describe("limit-bez-dogovora: тест отличает правильное от неправильного (на копиях входа)", () => {
  it("договор есть — «Пополнить» доступна, подписи про договор нет, цены активны; строка «не выданы» зовёт нажать «Пополнить»", () => {
    const v = limitBezDogovoraView(with_({ needContract: false }));
    expect(v).toMatchObject({ popolnitNelzya: false, podpis: null, cenyNeaktivny: false, pusto: true, pustoText: "Планировки ещё не выданы. Нажмите «Пополнить» — выставим счёт на оплату." });
    expect(v).not.toEqual(LIMIT_BEZ_DOGOVORA_VID);
  });

  it("пакет выдан (10, осталось 7), договора всё ещё нет — «Пополнить» неактивна, но цифры и полоса есть, «пусто» и строка «не выданы» сняты, полосы-предупреждения нет", () => {
    const v = limitBezDogovoraView(with_({ ...VYDAN, state: "active" }));
    expect(v).toMatchObject({ pusto: false, pustoText: null, paketName: "Платный", popolnitNelzya: true, big: "7", of: "10", bar: 70, state: "active", banner: "none", issued: "22 дек" });
  });

  it("пакет выдан и израсходован (10, осталось 0) — это не «ещё не выданы»: пусто считается по размеру, не по остатку", () => {
    const v = limitBezDogovoraView(with_({ ...VYDAN, remaining: 0 }));
    expect(v).toMatchObject({ pusto: false, pustoText: null, big: "0", of: "10", bar: 0, banner: "exhausted" });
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

  it("подпись про договор — та самая фраза макета, слово в слово", () => {
    expect(limitBezDogovoraView(LIMIT_BEZ_DOGOVORA_VHOD).podpis).toBe("Счёт выставим после договора — обратитесь к менеджеру.");
  });
});

describe("limit-bez-dogovora: полоса «мало» и порог письма", () => {
  it("осталось 1 из 10 (15 % от 10 — полторы штуки): полоса «Пакет почти закончился» (low), не «закончился» и не норма", () => {
    const v = limitBezDogovoraView(with_({ ...VYDAN, remaining: 1 }));
    expect(v).toMatchObject({ state: "low", banner: "low", big: "1", of: "10", bar: 10, pusto: false });
  });

  it("граница «мало»: из 100 при 15 — low (не больше 15 %), при 16 — норма, при 0 — закончился", () => {
    const b = { size: 100, lastTopup: 100, pack: "paid", issuedAt: "2026-12-22T09:00:00.000Z" } as const;
    expect(limitBezDogovoraView(with_({ ...b, remaining: 15 }))).toMatchObject({ state: "low", banner: "low" });
    expect(limitBezDogovoraView(with_({ ...b, remaining: 16 }))).toMatchObject({ state: "active", banner: "none" });
    expect(limitBezDogovoraView(with_({ ...b, remaining: 0 }))).toMatchObject({ state: "exhausted", banner: "exhausted" });
  });

  it("осталось 2 из 10 — ещё норма (1,5 < 2)", () => {
    expect(limitBezDogovoraView(with_({ ...VYDAN, remaining: 2 }))).toMatchObject({ state: "active", banner: "none", bar: 20 });
  });

  it("порог считается от ПОСЛЕДНЕГО ПОПОЛНЕНИЯ, а не от общего размера: размер 10 при пополнении 100 → «15», размер 100 при пополнении 10 → «1»", () => {
    expect(limitBezDogovoraView(with_({ size: 10, remaining: 10, lastTopup: 100 })).legendLow).toBe("осталось 15 и меньше");
    expect(limitBezDogovoraView(with_({ size: 100, remaining: 100, lastTopup: 10 })).legendLow).toBe("осталось 1 и меньше");
    expect(limitBezDogovoraView(with_({ size: 100, remaining: 100, lastTopup: 100 })).legendLow).toBe("осталось 15 и меньше");
  });

  it("и полоса берёт пополнение, а не размер: размер 100, пополнение 10, осталось 1 — low; размер 10, пополнение 100, осталось 16 — норма", () => {
    expect(limitBezDogovoraView(with_({ size: 100, remaining: 1, lastTopup: 10 })).state).toBe("low");
    expect(limitBezDogovoraView(with_({ size: 100, remaining: 5, lastTopup: 10 })).state).toBe("active"); // 5 > 1,5: от размера 100 было бы «мало»
    expect(limitBezDogovoraView(with_({ size: 10, remaining: 10, lastTopup: 100 })).state).toBe("low"); // 10 ≤ 15: от размера 10 было бы «норма»
    expect(limitBezDogovoraView(with_({ size: 10, remaining: 16, lastTopup: 100 })).state).toBe("active");
  });
});

describe("limit-bez-dogovora: «Пакеты по очереди» и срок сгорания", () => {
  const P1 = pk({ id: 1, kind: "test", qty: 10, price: null, at: "2026-12-01T09:00:00.000Z", left: 0, expiresAt: "2027-12-01T09:00:00.000Z" });
  const P2 = pk({ id: 2, kind: "paid", qty: 50, price: 149, at: "2026-12-22T09:00:00.000Z", left: 35, expiresAt: "2027-12-22T09:00:00.000Z" });

  it("два пакета: блок виден; строки — вид, цена (только у платного), дата; справа «использован» и «осталось 35 · до 22 дек 2027»", () => {
    const v = limitBezDogovoraView(with_({ size: 60, remaining: 35, lastTopup: 50, pack: "paid", packages: [P1, P2] }));
    expect(v.packagesShown).toBe(true);
    expect(v.packages).toEqual([
      { left: "10\u00a0планировок · тестовый · 1 дек", right: "использован" },
      { left: "50\u00a0планировок · оплачен · 149\u00a0₽/шт. · 22 дек", right: "осталось 35 · до 22 дек 2027" },
    ]);
  });

  it("один целый пакет — блок не показывается; один пакет со сгоревшим остатком — показывается, справа «сгорело 3»", () => {
    expect(limitBezDogovoraView(with_({ ...VYDAN, packages: [pk({ left: 7 })] })).packagesShown).toBe(false);
    const v = limitBezDogovoraView(with_({ ...VYDAN, packages: [pk({ kind: "comp", qty: 10, left: 7, burned: 3 })] }));
    expect(v.packagesShown).toBe(true);
    expect(v.packages).toEqual([{ left: "10\u00a0планировок · компенсация по претензии · 22 дек", right: "сгорело 3" }]);
  });

  it("слово «планировка» по числу: 1, 4, 5, 11, 21, 24 — границы склонения", () => {
    const words = (qty: number) => limitBezDogovoraView(with_({ ...VYDAN, packages: [pk({ qty, left: qty }), pk({ id: 2, qty: 1 })] })).packages[0]!.left.split(" · ")[0];
    expect([1, 4, 5, 11, 14, 21, 24].map(words)).toEqual(["1\u00a0планировка", "4\u00a0планировки", "5\u00a0планировок", "11\u00a0планировок", "14\u00a0планировок", "21\u00a0планировка", "24\u00a0планировки"]);
  });

  it("ближайшее сгорание: «5 планировок сгорят 15 янв 2027. …»; одна — «сгорит», две — «планировки»; пока пакет не выдан — фразы нет", () => {
    const at = "2027-01-15T09:00:00.000Z";
    const tail = "Пакет действует 12 месяцев с зачисления.";
    expect(limitBezDogovoraView(with_({ ...VYDAN, nearest: { at, qty: 5 } })).nearest).toBe(`5\u00a0планировок сгорят 15 янв 2027. ${tail}`);
    expect(limitBezDogovoraView(with_({ ...VYDAN, nearest: { at, qty: 1 } })).nearest).toBe(`1\u00a0планировка сгорит 15 янв 2027. ${tail}`);
    expect(limitBezDogovoraView(with_({ ...VYDAN, nearest: { at, qty: 2 } })).nearest).toBe(`2\u00a0планировки сгорят 15 янв 2027. ${tail}`);
    expect(limitBezDogovoraView(with_({ nearest: { at, qty: 5 } })).nearest).toBeNull();
    expect(limitBezDogovoraView(with_({ ...VYDAN, nearest: null })).nearest).toBeNull();
  });
});
