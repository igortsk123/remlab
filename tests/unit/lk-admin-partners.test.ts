import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { crossedLow, LOW_SHARE } from "@/lib/partner-api/limit";
import { chargeOf, leftLabel, mailLabel, num, statusOf } from "@/lib/admin/partners-view";

// «Админ → Партнёры» (кадр 8): статус, «хватит на», письмо — те же границы, что у письма партнёру.

describe("статус партнёра", () => {
  it("кадр 8: 7 из 10 — активен, 14 из 250 — мало, 0 из 10 — лимит истёк", () => {
    expect(statusOf(false, 7, 10)).toBe("active");
    expect(statusOf(false, 14, 250)).toBe("low");
    expect(statusOf(false, 0, 10)).toBe("exhausted");
    expect(statusOf(false, 612, 1000)).toBe("active");
  });

  it("граница 15 % — как у письма: на самой границе «мало», на единицу выше — активен", () => {
    expect(statusOf(false, 15, 100)).toBe("low");
    expect(statusOf(false, 16, 100)).toBe("active");
    expect(crossedLow(16, 15, 100)).toBe(true);
    expect(crossedLow(17, 16, 100)).toBe(false);
  });

  it("остановленный — «остановлен», даже если пакет пуст; нет пополнений — не «мало»", () => {
    expect(statusOf(true, 0, 10)).toBe("stopped");
    expect(statusOf(true, 100, 100)).toBe("stopped");
    expect(statusOf(false, 3, 0)).toBe("active");
  });
});

describe("«хватит на»", () => {
  it("по темпу последних 14 дней: дни, потом месяцы", () => {
    expect(leftLabel(7, 14)).toBe("≈ 7 дн.");
    expect(leftLabel(14, 14 * 14)).toBe("≈ 1 дн.");
    expect(leftLabel(612, 14 * 7)).toBe("≈ 3 мес.");
  });

  it("нет остатка или нет заданий за 14 дней — прочерк; очень долго — «больше 2 лет»", () => {
    expect(leftLabel(0, 20)).toBe("—");
    expect(leftLabel(50, 0)).toBe("нет данных");
    expect(leftLabel(10_000, 14)).toBe("больше 2 лет");
  });
});

describe("письмо при 15 %", () => {
  it("выключено / отправлено ДД.ММ / включено", () => {
    expect(mailLabel(false, null)).toBe("Выключено");
    expect(mailLabel(false, "2026-12-21T10:00:00Z")).toBe("Выключено");
    expect(mailLabel(true, "2026-12-21T10:00:00Z")).toBe("Отправлено 21 дек");
    expect(mailLabel(true, null)).toBe("Включено");
  });

  it("числа с неразрывным пробелом по тысячам", () => {
    expect(num(1000)).toBe("1\u00a0000");
    expect(num(612)).toBe("612");
    expect(num(20000)).toBe("20\u00a0000");
  });
});

describe("файлы, что уходят в браузер", () => {
  it("partners-view не тянет серверный код (база, файлы): иначе страница не собирается", () => {
    const src = readFileSync("lib/admin/partners-view.ts", "utf8");
    expect(src).not.toMatch(/from "@\/lib\/(partner-api\/limit|trial|db|admin\/partners)"/);
    expect(src).not.toMatch(/from "node:/);
  });

  it("серверный макет админки не передаёт каркасу иконки (функции через границу сервер/браузер не идут)", () => {
    const src = readFileSync("app/admin/(kabinet)/layout.tsx", "utf8");
    expect(src).not.toMatch(/components\/lk\/menu/);
    expect(src).not.toMatch(/sections=/);
  });

  it("порог 15 % в экране — тот же, что у письма", async () => {
    const { statusOf } = await import("@/lib/admin/partners-view");
    expect(statusOf(false, 100 * LOW_SHARE, 100)).toBe("low");
    expect(statusOf(false, 100 * LOW_SHARE + 1, 100)).toBe("active");
  });
});

describe("окно пакета: сколько добавится и сколько к оплате", () => {
  it("10 → 250, оплачено: добавка 240 — цена ступени ДОБАВКИ (130 ₽, «100–249») = 31 200 ₽, не по итогу 250", () => {
    expect(chargeOf(250, 10, "paid")).toEqual({ delta: 240, vid: "paid", unit: 130, sum: 31200 });
  });
  it("тест и компенсация бесплатны и в объём не входят; без изменения размера — ноль", () => {
    expect(chargeOf(250, 0, "test")).toMatchObject({ delta: 250, unit: 0, sum: 0 });
    expect(chargeOf(40, 0, "comp")).toMatchObject({ delta: 40, unit: 0, sum: 0 });
    expect(chargeOf(250, 250, "paid")).toMatchObject({ delta: 0, sum: 0 });
  });
  it("цена из выбранного счёта главнее сетки", () => {
    expect(chargeOf(110, 10, "paid", { qty: 100, unit: 175 })).toMatchObject({ delta: 100, unit: 175, sum: 17500 });
  });
  it("то же число, что кладёт в журнал сервер: количество — разница, цена — packPrice(разница)", async () => {
    const { packPrice } = await import("@/lib/partner-api/limit");
    for (const [size, issued] of [[250, 10], [100, 50], [1000, 250]] as const) expect(chargeOf(size, issued, "paid").unit).toBe(packPrice(size - issued));
  });
});
