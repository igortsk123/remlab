// Выдуманные листы для проверки «Доработать» (T-20261208-34): два листа (второй — в два этажа) и «ответ нейросети» на доработку.

import type { Itog, Izmenenie, Tochka } from "../../lib/etazhi/stranica/api";

export const LISTY = ["list-odin", "list-dva"] as const;

/** Квартира 8×6 м: две комнаты и перегородка на `x` метрах. */
function plan(x: number, name: string) {
  const w = (id: string, a: Tochka, b: Tochka, kind = "exterior") => ({ id, from: a, to: b, kind });
  const komnata = (id: string, n: string, x0: number, x1: number) => ({ id, name: n, polygon: [[x0, 0], [x1, 0], [x1, 6], [x0, 6]], area: (x1 - x0) * 6 });
  return {
    version: 1, units: "m", name: "План квартиры",
    levels: [{
      id: "L1", name: "Этаж 1",
      walls: [w("w1", [0, 0], [8, 0]), w("w2", [8, 0], [8, 6]), w("w3", [8, 6], [0, 6]), w("w4", [0, 6], [0, 0]), w("w5", [x, 0], [x, 6], "partition")],
      rooms: [komnata("r1", "Гостиная", 0, x), komnata("r2", name, x, 8)],
      openings: [], furniture: [],
    }],
  };
}

function risunok(x: number, name: string): string {
  const t = (cx: number, s: string) => `<text x="${cx}" y="300" font-size="36" text-anchor="middle">${s}</text>`;
  return `<svg xmlns="http://www.w3.org/2000/svg" width="890" height="690" viewBox="-45 -45 890 690"><rect x="0" y="0" width="800" height="600" fill="#fff" stroke="#1c1917" stroke-width="30"/>` +
    `<line x1="${x * 100}" y1="0" x2="${x * 100}" y2="600" stroke="#1c1917" stroke-width="10"/>${t(x * 50, "Гостиная")}${t((x * 100 + 800) / 2, name)}</svg>`;
}

const stalo = plan(4, "Кабинет");
const kontur = (x0: number, x1: number): Tochka[] => [[x0, 0], [x1, 0], [x1, 6], [x0, 6]];
const izmeneniya: Izmenenie[] = [
  { uroven: "L1", vid: "stena", chto: "izmeneno", v_ramke: true, bylo: [[5, 0], [5, 6]], stalo: [[4, 0], [4, 6]] },
  { uroven: "L1", vid: "podpis", chto: "izmeneno", v_ramke: true, bylo: kontur(5, 8), stalo: kontur(4, 8) },
  { uroven: "L1", vid: "ploshchad", chto: "izmeneno", v_ramke: false, bylo: kontur(0, 5), stalo: kontur(0, 4) },
];

/** План и сборка листа, как их отдаёт воркер. */
const sborka = (p: ReturnType<typeof plan>) => ({
  plan: p,
  result: {
    panels: [{
      id: "p0", openings: [], walls: [],
      rooms: p.levels[0]!.rooms.map((r, i) => ({ id: `p0-r${i}`, name: r.name, contour: r.polygon.map(([a, b]) => [a! * 100, b! * 100]) })),
    }],
  },
});

export const ITOG: Omit<Itog, "versiya"> = { ...sborka(stalo), bylo: sborka(plan(5, "Спальня")), izmeneniya };

const kartochka = (n: string, svg: number) => `<article class="card" data-walk="walk/${n}.json"><h2>${n}</h2><figure class="col"><img src="sheet/${n}.svg" alt=""></figure>` +
  `<figure class="col">${Array.from({ length: svg }, (_, i) => `<img src="svg/${n}-${i}.svg" alt="">`).join("")}</figure></article>`;

/** Файлы страницы (кроме самой листалки): путь → содержимое. */
export function fajly(): Map<string, string> {
  const walk = (etazhi: string[]) => JSON.stringify({ ...plan(5, "Спальня"), levels: etazhi.map((name, i) => ({ ...plan(5, "Спальня").levels[0]!, id: `L${i + 1}`, name })) });
  return new Map([
    ["dannye.html", `<!doctype html><meta charset="utf-8"><button data-tab="list">проверка</button><section id="list" role="tabpanel" data-pw="3d/planwalk.html">${kartochka(LISTY[0], 1)}${kartochka(LISTY[1], 2)}</section>`],
    ...LISTY.map((n) => [`sheet/${n}.svg`, risunok(5, "Спальня")] as [string, string]),
    [`svg/${LISTY[0]}-0.svg`, risunok(5, "Спальня")],
    [`svg/${LISTY[1]}-0.svg`, risunok(5, "Спальня")],
    [`svg/${LISTY[1]}-1.svg`, risunok(3, "Мансарда")],
    [`walk/${LISTY[0]}.json`, walk(["Этаж 1"])],
    [`walk/${LISTY[1]}.json`, walk(["Этаж 1", "Этаж 2"])],
    ["3d/planwalk.html", "<!doctype html><meta charset=\"utf-8\"><p>3D</p>"],
  ]);
}
