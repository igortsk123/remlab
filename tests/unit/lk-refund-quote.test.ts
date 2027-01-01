import { describe, expect, it } from "vitest";
import { priceKop, quoteRefund, refundable, type RefundPack } from "@/lib/lk/refund-quote";

// Расчёт возврата остатка (Астра №964). Время — всегда параметр (не «сегодня»), чтобы тест не зависел от даты запуска.
const NOW = new Date("2027-03-01T12:00:00Z");
const pack = (id: number, left: number, price: number | null, expiresAt: string, kind: RefundPack["kind"] = "paid"): RefundPack => ({ id, kind, left, price, expiresAt });

// Два оплаченных пакета по РАЗНЫМ ценам: у первого срок раньше. Сетка цен сегодня другая — считаем по цене, записанной на пакете.
const A = pack(11, 7, 199, "2027-06-01T00:00:00Z");
const B = pack(12, 50, 149, "2027-09-01T00:00:00Z");

describe("полный возврат", () => {
  it("каждый пакет по своей цене; сумма в копейках; full = true", () => {
    const q = quoteRefund([A, B], undefined, NOW);
    expect(q).toEqual({
      ok: true, full: true, qty: 57, sumKop: 7 * 19900 + 50 * 14900, available: 57, availableKop: 7 * 19900 + 50 * 14900,
      lines: [{ packId: 11, qty: 7, priceKop: 19900, sumKop: 139300 }, { packId: 12, qty: 50, priceKop: 14900, sumKop: 745000 }],
    });
  });

  it("количество, равное всему доступному, — тоже полный возврат, а не отказ", () => {
    const q = quoteRefund([A, B], 57, NOW);
    expect(q.ok && q.full && q.sumKop).toBe(884300);
  });
});

describe("частичный возврат", () => {
  it("снимает с пакета, сгорающего раньше; остаток берёт из следующего", () => {
    const q = quoteRefund([B, A], 9, NOW);   // порядок на входе не важен
    expect(q.ok).toBe(true);
    if (!q.ok) return;
    expect(q.full).toBe(false);
    expect(q.lines).toEqual([{ packId: 11, qty: 7, priceKop: 19900, sumKop: 139300 }, { packId: 12, qty: 2, priceKop: 14900, sumKop: 29800 }]);
    expect(q.sumKop).toBe(169100);
    expect(q.qty).toBe(9);
  });

  it("меньше остатка первого пакета — одна строка, второй пакет не тронут", () => {
    const q = quoteRefund([A, B], 3, NOW);
    expect(q.ok && q.lines).toEqual([{ packId: 11, qty: 3, priceKop: 19900, sumKop: 59700 }]);
  });

  it("у пакетов один срок — первым идёт меньший номер", () => {
    const x = pack(21, 2, 100, "2027-07-01T00:00:00Z");
    const y = pack(20, 2, 120, "2027-07-01T00:00:00Z");
    const q = quoteRefund([x, y], 3, NOW);
    expect(q.ok && q.lines.map((l) => [l.packId, l.qty])).toEqual([[20, 2], [21, 1]]);
  });

  it("исходные пакеты не меняются", () => {
    const before = JSON.stringify([B, A]);
    const input = [B, A];
    quoteRefund(input, 9, NOW);
    expect(JSON.stringify(input)).toBe(before);
  });
});

describe("что деньгами не возвращается", () => {
  it("пробный и подаренный пакеты, пакет без цены и с нулевой ценой — мимо; в отказе видно, сколько там осталось", () => {
    const packs = [pack(1, 10, null, "2027-06-01T00:00:00Z", "test"), pack(2, 5, null, "2027-06-01T00:00:00Z", "comp"), pack(3, 4, null, "2027-06-01T00:00:00Z"), pack(4, 6, 0, "2027-06-01T00:00:00Z")];
    expect(refundable(packs, NOW)).toEqual([]);
    expect(quoteRefund(packs, undefined, NOW)).toEqual({ ok: false, error: "no_balance", available: 0, availableKop: 0, notPaid: 15, expired: 0, noPrice: 10 });
  });

  it("вид пакета решает сам по себе: пробный и подаренный с проставленной ценой всё равно не возвращаются", () => {
    const packs = [pack(31, 10, 199, "2027-06-01T00:00:00Z", "test"), pack(32, 5, 199, "2027-06-01T00:00:00Z", "comp")];
    expect(refundable(packs, NOW)).toEqual([]);
    expect(quoteRefund(packs, 1, NOW)).toMatchObject({ ok: false, error: "no_balance", available: 0, notPaid: 15 });
    expect(quoteRefund([...packs, A], undefined, NOW)).toMatchObject({ ok: true, qty: 7, sumKop: 139300 });
  });

  it("пакет со сроком ровно «сейчас» или раньше уже не возвращается; срок на секунду позже — возвращается", () => {
    const gone = pack(5, 3, 199, "2027-03-01T12:00:00Z");
    const old = pack(6, 2, 199, "2027-01-01T00:00:00Z");
    const live = pack(7, 4, 199, "2027-03-01T12:00:01Z");
    expect(refundable([gone, old, live], NOW).map((p) => p.id)).toEqual([7]);
    const q = quoteRefund([gone, old], undefined, NOW);
    expect(q).toMatchObject({ ok: false, error: "no_balance", expired: 5 });
  });

  it("пакет с нулевым остатком не попадает в строки", () => {
    const q = quoteRefund([pack(8, 0, 199, "2027-06-01T00:00:00Z"), B], 1, NOW);
    expect(q.ok && q.lines.map((l) => l.packId)).toEqual([12]);
  });
});

describe("отказы", () => {
  it("больше доступного — too_much, в ответе сколько доступно", () => {
    const q = quoteRefund([A, B], 58, NOW);
    expect(q).toMatchObject({ ok: false, error: "too_much", available: 57, availableKop: 884300 });
  });

  it("не целое, ноль, минус, не число — bad_qty; проверка идёт раньше остатка", () => {
    for (const bad of [0, -1, 1.5, Number.NaN, Number.POSITIVE_INFINITY]) {
      expect(quoteRefund([A, B], bad, NOW), String(bad)).toMatchObject({ ok: false, error: "bad_qty" });
    }
    expect(quoteRefund([], 0, NOW)).toMatchObject({ ok: false, error: "bad_qty" });
  });

  it("пусто — no_balance (и для полного, и для частичного)", () => {
    expect(quoteRefund([], undefined, NOW)).toMatchObject({ ok: false, error: "no_balance" });
    expect(quoteRefund([], 1, NOW)).toMatchObject({ ok: false, error: "no_balance" });
  });
});

describe("деньги — целые копейки", () => {
  it("цена с копейками не даёт хвоста плавающей точки", () => {
    expect(19.99 * 100).not.toBe(1999);   // так и считать нельзя
    expect(priceKop(19.99)).toBe(1999);
    const q = quoteRefund([pack(9, 3, 19.99, "2027-06-01T00:00:00Z")], undefined, NOW);
    expect(q.ok && q.sumKop).toBe(5997);
    expect(q.ok && Number.isInteger(q.sumKop)).toBe(true);
  });

  it("цена не число, ноль, минус — не цена; меньше копейки — тоже (иначе пакет «возвращается» на 0 копеек)", () => {
    for (const bad of [null, undefined, 0, -5, Number.NaN, Number.POSITIVE_INFINITY, 0.004]) expect(priceKop(bad), String(bad)).toBeNull();
    expect(priceKop(0.01)).toBe(1);
    expect(refundable([pack(41, 3, 0.004, "2027-06-01T00:00:00Z")], NOW)).toEqual([]);
  });
});

describe("срок — по моменту времени, не по тексту", () => {
  it("срок со смещением и срок в Z: раньше тот, что раньше по времени", () => {
    const x = pack(51, 2, 100, "2027-06-01T03:00:00+03:00");   // 00:00Z
    const y = pack(52, 2, 100, "2027-06-01T01:00:00Z");
    const q = quoteRefund([y, x], 3, NOW);
    expect(q.ok && q.lines.map((l) => [l.packId, l.qty])).toEqual([[51, 2], [52, 1]]);
  });

  it("запись с долями секунды и без — та же шкала времени", () => {
    const x = pack(53, 1, 100, "2027-06-01T00:00:00.500Z");
    const y = pack(54, 1, 100, "2027-06-01T00:00:00Z");
    const q = quoteRefund([x, y], 1, NOW);
    expect(q.ok && q.lines[0]?.packId).toBe(54);
  });

  it("дата не разобралась (пусто, мусор) — пакет считается сгоревшим: денег нет, остаток виден в expired", () => {
    const packs = [pack(55, 4, 199, ""), pack(56, 3, 199, "не дата")];
    expect(refundable(packs, NOW)).toEqual([]);
    expect(quoteRefund(packs, undefined, NOW)).toMatchObject({ ok: false, error: "no_balance", expired: 7, notPaid: 0, noPrice: 0 });
  });
});

describe("остаток больше размера пакета", () => {
  it("если размер передан, считается не больше размера — за не купленное деньги не выходят", () => {
    const q = quoteRefund([{ ...pack(61, 120, 130, "2027-06-01T00:00:00Z"), qty: 100 }], undefined, NOW);
    expect(q).toMatchObject({ ok: true, qty: 100, sumKop: 100 * 13000, available: 100 });
    expect(quoteRefund([{ ...pack(61, 120, 130, "2027-06-01T00:00:00Z"), qty: 100 }], 101, NOW)).toMatchObject({ ok: false, error: "too_much", available: 100 });
  });

  it("размер не передан — остаток как есть; остаток меньше размера не увеличивается", () => {
    expect(quoteRefund([pack(62, 7, 100, "2027-06-01T00:00:00Z")], undefined, NOW)).toMatchObject({ ok: true, qty: 7 });
    expect(quoteRefund([{ ...pack(63, 7, 100, "2027-06-01T00:00:00Z"), qty: 100 }], undefined, NOW)).toMatchObject({ ok: true, qty: 7 });
  });
});

describe("отказ: куда делся остаток — каждая штука в одной графе", () => {
  it("сгоревший пробный — только expired; живой пробный — notPaid; оплаченный без цены — noPrice; нулевой остаток не считается", () => {
    const packs = [
      pack(71, 3, null, "2027-01-01T00:00:00Z", "test"),   // вышел срок
      pack(72, 5, null, "2027-06-01T00:00:00Z", "comp"),   // подаренный
      pack(73, 4, null, "2027-06-01T00:00:00Z"),           // оплачен, цены нет
      pack(74, 0, null, "2027-06-01T00:00:00Z", "test"),   // пусто
      pack(75, 2, 199, "2027-01-01T00:00:00Z"),            // оплачен, но срок вышел
    ];
    expect(quoteRefund(packs, undefined, NOW)).toEqual({ ok: false, error: "no_balance", available: 0, availableKop: 0, notPaid: 5, expired: 5, noPrice: 4 });
  });
});

describe("количество: только число; null — не «вернуть всё»", () => {
  it("null и строка — bad_qty; не передано — полный возврат", () => {
    expect(quoteRefund([A, B], null as unknown as number, NOW)).toMatchObject({ ok: false, error: "bad_qty" });
    expect(quoteRefund([A, B], "3" as unknown as number, NOW)).toMatchObject({ ok: false, error: "bad_qty" });
    expect(quoteRefund([A, B], undefined, NOW)).toMatchObject({ ok: true, full: true, qty: 57 });
  });
});

describe("частичный возврат: доступное показано по всему остатку, а не по взятому", () => {
  it("available и availableKop — всё возвращаемое, qty и sumKop — взятое", () => {
    const q = quoteRefund([A, B], 3, NOW);
    expect(q).toMatchObject({ ok: true, full: false, qty: 3, sumKop: 59700, available: 57, availableKop: 884300 });
  });
});
