import { describe, expect, it } from "vitest";

import TUR_EKRAN from "@/tools/scout/rules/tur-ekran.json";
import { chitat } from "../../tools/etazhi-stranica/inject-pokaz";

// Z28 Б1 (владелец TG 6084, директор 17.12 ❓10): на /try мебель плана — расстановка нейросети, предметы комнаты — вариант каталога; по месту ≤ 15 см они не
// сходились, связи не было и кнопок «☑ Мебель» / «Изменить расстановку» тоже. Выключатель `plan_svyaz_po_roli` (по умолчанию выкл.) связывает по роли и ближайшему.
// Настоящий код страницы (prRol, prSvyazRoli, prSvyaz) на подставных данных; числа — спальня-1 живого задания G7qzm83… (кровать плана 110;180, варианта 102;160).
const c = chitat();

function stand(vkl: boolean) {
  const a = c.vid.indexOf("  function prRol("), b = c.vid.indexOf("  // предмет плана → как его видят правила расстановки");
  if (a < 0 || b < a) throw new Error("в слое показа нет prRol … prSvyaz");
  const komId = (f: { kom?: string }) => { const s = String(f.kom || ""), i = s.indexOf(":"); return i < 0 ? "" : s.slice(i + 1); };
  const room = { id: "bedroom-1", x: 0, y: 0 };
  const items = [
    { role: "кровать", x: 102, y: 160 }, { role: "тумба прикроватная", x: 18, y: 66 },
    { role: "шкаф", x: 325, y: 70 }, { role: "комод", x: 329, y: 194 },
  ];
  const w = { __TOUR_EKRAN: vkl ? { plan_svyaz_po_roli: true } : {} };
  const f = new Function("window", "prKomId", "prKomnata", "variantOf", "allVariants", `${c.vid.slice(a, b)}\nreturn {prRol, prSvyazRoli, prSvyaz};`)(
    w, komId, (P: { rooms: unknown[] }) => P.rooms[0], () => 0, () => [{ items }],
  ) as { prRol: (s: string) => string; prSvyazRoli: (its: unknown[], l: unknown[], r: unknown) => number[]; prSvyaz: (P: unknown) => void };
  return { ...f, room, items };
}

const predmet = (type: string, x: number, y: number) => ({ type, c: [x / 100, y / 100], kom: "k:bedroom-1", flat: false, rsK: 0 });

describe("«Планировка» /try: связь предмета плана с предметом комнаты по роли", () => {
  it("выключатель в правиле есть и включён (17.12, владелец TG 6356 №46)", () => {
    expect((TUR_EKRAN as Record<string, unknown>).plan_svyaz_po_roli).toBe(true);
    expect(String((TUR_EKRAN as Record<string, unknown>)._plan_svyaz_po_roli_why).length).toBeGreaterThan(30);
  });

  it("выкл.: кровать плана в 21 см от кровати комнаты не связывается — как было (кнопок нет)", () => {
    const s = stand(false);
    const P = { trFurn: [predmet("кровать", 110, 180), predmet("шкаф", 305, 137)], rooms: [s.room] };
    s.prSvyaz(P);
    expect(P.trFurn.map((f) => f.rsK)).toEqual([-1, -1]);
  });

  it("вкл.: связь по роли, без порога 15 см — кровать ↔ кровать, шкаф ↔ шкаф, а не по порядку", () => {
    const s = stand(true);
    const P = { trFurn: [predmet("шкаф", 305, 137), predmet("кровать", 110, 180)], rooms: [s.room] };
    s.prSvyaz(P);
    expect(P.trFurn.map((f) => f.rsK)).toEqual([2, 0]);     // шкаф → предмет 2, кровать → предмет 0
  });

  it("вкл.: предмета такой роли в комнате нет — не связывается с другим (диван не станет комодом)", () => {
    const s = stand(true);
    expect(s.prSvyazRoli(s.items, [predmet("диван", 329, 194), predmet("комод", 340, 200)] as never, s.room)).toEqual([-1, 3]);
  });

  it("вкл.: два предмета одной роли делят пары от ближайшей, один предмет комнаты — одному предмету плана", () => {
    const s = stand(true);
    const dve = [...s.items, { role: "тумба прикроватная 2", x: 200, y: 66 }];
    const k = s.prSvyazRoli(dve, [predmet("тумба прикроватная", 190, 70), predmet("тумба прикроватная", 25, 60)] as never, s.room);
    expect(k).toEqual([4, 1]);                              // «…2» — та же роль, что «тумба прикроватная»; ближний к 190 — №4
    expect(s.prRol("Тумба прикроватная 2")).toBe("тумба прикроватная");
  });

  it("вкл.: предметов плана больше, чем комнаты, — лишние остаются без связи", () => {
    const s = stand(true);
    const k = s.prSvyazRoli(s.items, [predmet("кровать", 110, 180), predmet("кровать", 300, 300)] as never, s.room);
    expect(k.filter((v) => v >= 0)).toEqual([0]);
    expect(k).toContain(-1);
  });
});
