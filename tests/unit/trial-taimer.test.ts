import { describe, expect, it } from "vitest";
import type { TrialJobView } from "@/contracts/trial";
import { ETAZHI_TITLES, etazhiTitle, pauseOf, progressOf, stepsOf, workAt, workSec, type JobLike } from "@/lib/trial/steps";
import { landingText } from "@/components/trial/landing-text";
import { textOf } from "@/lib/trial/i18n";

// T-try-taimer-shagi (владелец 29.11, TG 2361): таймер /try считает только время работы системы (загрузка → таблица, «Далее» → итог);
// пока таблица у человека — пауза. Шаги — по делу: лист читается → таблица (ход человека) → 3D-план строится → ответ проверяется → готово,
// только реально бывшие. Данные — настоящее задание 43a40flN… (стадии воркера идут ДВАЖДЫ: до таблицы и после «Далее»).
const T0 = "2026-11-29T18:47:04.218Z";
const at = (sec: number) => new Date(Date.parse(T0) + sec * 1000).toISOString();
const base = (over: Partial<JobLike> = {}): JobLike => ({
  id: "x".repeat(22), status: "running", stage: "raster", stages: [], createdAt: T0, finishedAt: null, elapsedSec: 0,
  queueAhead: null, workerAlive: true, errorCode: null, resultVersion: 0, bundleVersion: 0, rebuild: null, rebuildError: null,
  reader: "etazhi", queueBusy: false, askSizes: false, listing: null, listingError: null, roomEdit: null, roomEditError: null, tourUpdate: null,
  ask: null, ...over,
}) as JobLike;
type St = TrialJobView["stages"];
// 0 с — загрузка; 2 с — читается лист; ~11 с — таблица на экране; человек правит до 214 с («Далее»); 214,7 с — воркер взял снова; 299 с — walls; 308 — export; 313 — готово
const PHASE1: St = [{ stage: "raster", at: at(0.3) }, { stage: "labels", at: at(2.5) }];
const PHASE2: St = [{ stage: "raster", at: at(214.7) }, { stage: "labels", at: at(215.2) }];
const WALLS: St = [{ stage: "walls", at: at(299.4) }, { stage: "export", at: at(307.9) }, { stage: "done", at: at(313.6) }];
const done = (): JobLike => base({ status: "done", stage: "done", finishedAt: at(313.6), elapsedSec: 313, komnaty: { state: "go" }, stages: [...PHASE1, ...PHASE2, ...WALLS] });
const wait = (): JobLike => base({ stage: "labels", status: "queued", elapsedSec: 80, komnaty: { state: "wait" }, stages: PHASE1 });

describe("таймер: время работы системы без времени у таблицы", () => {
  it("готовое задание: 313 с с загрузки − пауза (таблица показана на 11-й секунде, «Далее» на 214,7-й) = 109 с", () => {
    const j = done();
    const mark = 11;                                   // страница увидела таблицу на 11-й секунде
    expect(pauseOf(j, mark)).toEqual({ from: 11, to: 214.7 });
    expect(Math.round(workSec(j, j.elapsedSec, mark))).toBe(109);
  });

  it("−контроль: старая формула (все секунды с загрузки, с таблицей) даёт 313 — не то число, и проверка на ней красная", () => {
    const j = done(), old = j.elapsedSec;              // так считал таймер до правки
    expect(old).toBe(313);
    expect(Math.round(workSec(j, old, 11))).not.toBe(old);
    expect(() => expect(Math.round(workSec(j, old, 11))).toBe(old)).toThrow();
  });

  it("пока таблица у человека время стоит, сколько бы он ни правил", () => {
    const j = wait();
    expect(workSec(j, 20, 11)).toBe(11);
    expect(workSec(j, 80, 11)).toBe(11);
    expect(workSec(j, 4000, 11)).toBe(11);
    expect(workSec(j, 5, 11)).toBe(5);                 // до таблицы идёт как обычно
  });

  it("«Далее» нажато, воркер ещё не взял: стоит; взял (второй raster) — идёт дальше без скачка", () => {
    const go = base({ stage: "labels", status: "queued", komnaty: { state: "go" }, stages: PHASE1 });
    expect(workSec(go, 230, 11)).toBe(11);
    const taken = base({ komnaty: { state: "go" }, stages: [...PHASE1, ...PHASE2] });
    const r = pauseOf(taken, 11)!.to!;
    expect(workSec(taken, r, 11)).toBeCloseTo(11, 5);         // в момент «взял» — ровно там, где остановились
    expect(workSec(taken, r + 30, 11)).toBeCloseTo(41, 5);    // дальше — секунда в секунду
  });

  it("без метки (страницу открыли на готовом/на таблице): начало паузы — начало последней стадии первого захода", () => {
    expect(pauseOf(done())!.from).toBeCloseTo(2.5, 5);
    expect(workSec(wait(), 80)).toBeCloseTo(2.5, 5);
  });

  it("задания без таблицы (komnaty пуст), и прежний путь: время как раньше", () => {
    const plain = base({ status: "done", stage: "done", finishedAt: at(80), elapsedSec: 80, stages: [{ stage: "raster", at: at(1) }, { stage: "walls", at: at(40) }, { stage: "done", at: at(80) }] });
    expect(pauseOf(plain, 5)).toBeNull();
    expect(workSec(plain, 80, 5)).toBe(80);
    expect(workAt(null, 12.5)).toBe(12.5);
  });

  it("повторный заход без таблицы (сбой и повтор попытки) паузой не считается", () => {
    const retry = base({ komnaty: null, stages: [...PHASE1, ...PHASE2] });
    expect(workSec(retry, 300, 11)).toBe(300);
  });
});

describe("шаги: по делу системы, только реально бывшие", () => {
  const titles = (j: JobLike, lang: "ru" | "en" = "ru") => stepsOf(j, lang).map((s) => s.title);
  const st = (j: JobLike) => stepsOf(j, "en").map((s) => `${s.key}:${s.state}`);

  it("полный путь: получен → читается → таблица → 3D строится → проверяется → готово (RU и EN)", () => {
    expect(titles(done())).toEqual(["План получен", "Лист читается", "Таблица размеров — ваша очередь", "3D-план строится", "Ответ проверяется", "Готово"]);
    expect(titles(done(), "en")).toEqual(["Plan received", "Reading the sheet", "Room sizes: your turn", "Building the 3D plan", "Checking the result", "Ready"]);
    expect(stepsOf(done(), "en").every((s) => s.state === "done")).toBe(true);
  });

  it("читается лист: первый заход крутится, остальное впереди", () => {
    expect(st(base({ stage: "labels", stages: PHASE1 }))).toEqual(["received:done", "read:run", "table:next", "build:next", "check:next", "ready:next"]);
  });

  it("ждёт таблицу: шаг человека горит, без времени и с подписью «время не идёт»; чтение готово со временем показа", () => {
    const s = stepsOf(wait(), "ru", 11);
    expect(s.map((x) => x.state)).toEqual(["done", "done", "hold", "next", "next", "next"]);
    expect(s[1]!.atSec).toBe(11);                      // лист прочитан к 11-й секунде
    expect(s[2]).toMatchObject({ atSec: null, sub: "время не идёт" });
    expect(stepsOf(wait(), "en")[2]!.sub).toBe("timer paused");
  });

  it("после «Далее»: строится 3D-план → проверяется → готово; времена шагов — по часам системы, без паузы", () => {
    const building = base({ stage: "labels", komnaty: { state: "go" }, stages: [...PHASE1, ...PHASE2] });
    expect(st(building)).toEqual(["received:done", "read:done", "table:done", "build:run", "check:next", "ready:next"]);
    const s = stepsOf(done(), "ru", 11);
    expect(s.map((x) => x.atSec)).toEqual([0, 11, null, 95, 104, 109]);   // 299,4 / 307,9 / 313,6 с минус пауза 203,7 с (с 11-й по 214,7-ю), вниз; последний = таймер 109
    expect(s.find((x) => x.key === "table")!.atSec).toBeNull();                         // у шага человека времени нет
  });

  it("«Далее» нажато, воркер ещё не взял: 3D-план уже «строится» (ход системы), хоть задание и в очереди", () => {
    const go = base({ stage: "labels", status: "queued", komnaty: { state: "go" }, stages: PHASE1 });
    expect(st(go)).toEqual(["received:done", "read:done", "table:done", "build:run", "check:next", "ready:next"]);
  });

  it("идёт проверка и сборка: проверяется — крутится, потом «Готово» крутится на сборке 3D", () => {
    const checking = base({ stage: "walls", komnaty: { state: "go" }, stages: [...PHASE1, ...PHASE2, WALLS[0]!] });
    expect(st(checking)).toEqual(["received:done", "read:done", "table:done", "build:done", "check:run", "ready:next"]);
    const exporting = base({ stage: "export", komnaty: { state: "go" }, stages: [...PHASE1, ...PHASE2, WALLS[0]!, WALLS[1]!] });
    expect(st(exporting)).toEqual(["received:done", "read:done", "table:done", "build:done", "check:done", "ready:run"]);
  });

  it("проверки не было (нет стадии walls) — шага «Ответ проверяется» у готового задания нет; таблицы не было — и её шагов нет", () => {
    const noCheck = base({ status: "done", stage: "done", finishedAt: at(60), elapsedSec: 60, komnaty: { state: "go" },
      stages: [...PHASE1, ...PHASE2, { stage: "export", at: at(50) }, { stage: "done", at: at(60) }] });
    expect(titles(noCheck, "en")).toEqual(["Plan received", "Reading the sheet", "Room sizes: your turn", "Building the 3D plan", "Ready"]);
    const noTable = base({ status: "done", stage: "done", finishedAt: at(80), elapsedSec: 80,
      stages: [{ stage: "raster", at: at(1) }, { stage: "walls", at: at(40) }, { stage: "done", at: at(80) }] });
    expect(titles(noTable, "en")).toEqual(["Plan received", "Reading the sheet", "Checking the result", "Ready"]);
  });

  it("не удалось: ничего не крутится", () => {
    expect(stepsOf(base({ status: "failed", stage: "labels", komnaty: { state: "go" }, stages: [...PHASE1, ...PHASE2] }), "en").some((s) => s.state === "run" || s.state === "hold")).toBe(false);
  });

  it("полоска после «Далее» не откатывается назад к началу", () => {
    const before = progressOf(base({ stage: "labels", status: "queued", komnaty: { state: "wait" }, stages: PHASE1 }));
    const after = progressOf(base({ stage: "raster", status: "running", komnaty: { state: "go" }, stages: [...PHASE1, ...PHASE2.slice(0, 1)] }));
    expect(after).toBeGreaterThanOrEqual(before);
  });
});

describe("один источник текстов шагов и подписи", () => {
  it("образец на лендинге берёт названия из steps.ts: двух разных списков нет", () => {
    for (const lang of ["ru", "en"] as const) {
      const subs = landingText(lang).waiting.subs;
      expect(Object.keys(subs).every((k) => k in ETAZHI_TITLES)).toBe(true);
      expect(landingText(lang).waiting).not.toHaveProperty("steps");
      expect(etazhiTitle("table", lang)).toBe(ETAZHI_TITLES.table[lang]);
    }
  });

  it("подпись таймера — честная, не «с загрузки»", () => {
    expect(textOf("ru").wait.timerLabel).toBe("Время работы системы");
    expect(textOf("en").wait.timerLabel).toBe("System working time");
    expect(textOf("ru").wait.timerCap).toBe("работа системы");
    for (const lang of ["ru", "en"] as const) expect(textOf(lang).wait.timerLabel).not.toMatch(/с загрузки|since upload/i);
  });

  it("тексты шагов короткие: в строку на телефоне (≤ 34 знаков)", () => {
    for (const k of Object.keys(ETAZHI_TITLES) as (keyof typeof ETAZHI_TITLES)[]) for (const lang of ["ru", "en"] as const) expect(ETAZHI_TITLES[k][lang].length).toBeLessThanOrEqual(34);
  });
});
