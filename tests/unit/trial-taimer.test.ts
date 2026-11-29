import { describe, expect, it } from "vitest";
import type { TrialJobView } from "@/contracts/trial";
import { ETAZHI_TITLES, etazhiTitle, furnishTitle, pauseOf, progressOf, stepsOf, workAt, workSec, type JobLike } from "@/lib/trial/steps";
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

// T-try-taimer-2: точная пауза — поля вида задания `komnaty.shownAt` (таблица отдана) и `komnaty.goAt` («Далее»), пишутся сервером один раз
describe("точная пауза: komnaty.shownAt / goAt", () => {
  const SHOWN = 11.4, GO = 214.1;                      // не совпадают ни с меткой страницы (11), ни со вторым raster (214,7): видно, откуда взято
  const exact = (over: Partial<JobLike> = {}, k: { state: "wait" | "go"; shownAt?: string | null; goAt?: string | null } = { state: "go", shownAt: at(SHOWN), goAt: at(GO) }): JobLike =>
    ({ ...done(), komnaty: k, ...over });

  it("оба поля есть: пауза = goAt − shownAt, метка страницы и стадии не нужны; таймер готового = 313 − 202,7", () => {
    const j = exact();
    expect(pauseOf(j)).toEqual({ from: expect.closeTo(SHOWN, 5), to: expect.closeTo(GO, 5) });
    expect(pauseOf(j, 5)!.from).toBeCloseTo(SHOWN, 5);                    // метка (5 с) — только запасной путь, поля главнее
    expect(workSec(j, j.elapsedSec)).toBeCloseTo(313 - (GO - SHOWN), 5);
    expect(Math.round(workSec(j, j.elapsedSec))).toBe(110);
  });

  it("−контроль: на старом коде (метка/стадии) пауза другая и проверка «точно по полям» красная", () => {
    const old = pauseOf(done(), 11)!;                                      // то же задание без полей: пауза от метки 11 до второго raster 214,7
    expect(old.from).toBe(11);
    expect(old.to).toBeCloseTo(214.7, 5);
    expect(() => expect(old.from).toBeCloseTo(SHOWN, 5)).toThrow();
    expect(() => expect(old.to).toBeCloseTo(GO, 5)).toThrow();
  });

  it("только shownAt (таблица ждёт «Далее»): пауза открыта с точного начала, таймер стоит на нём", () => {
    const w = { ...wait(), komnaty: { state: "wait" as const, shownAt: at(SHOWN), goAt: null } };
    expect(pauseOf(w, 5)).toEqual({ from: expect.closeTo(SHOWN, 5), to: null });
    expect(workSec(w, 80)).toBeCloseTo(SHOWN, 5);
    expect(workSec(w, 4000)).toBeCloseTo(SHOWN, 5);
  });

  it("только goAt (shownAt нет, старое задание): начало — запасной путь (метка, иначе стадия labels), конец — точный goAt", () => {
    const j = exact({}, { state: "go", shownAt: null, goAt: at(GO) });
    expect(pauseOf(j, 11)).toEqual({ from: 11, to: expect.closeTo(GO, 5) });
    expect(pauseOf(j)!.from).toBeCloseTo(2.5, 5);
  });

  it("ни одного поля (старые задания, поля null): прежний запасной путь без изменений", () => {
    const j = exact({}, { state: "go", shownAt: null, goAt: null });
    expect(pauseOf(j, 11)).toEqual({ from: 11, to: expect.closeTo(214.7, 5) });
    expect(pauseOf({ ...done(), komnaty: { state: "go" } }, 11)).toEqual(pauseOf(j, 11));
    expect(Math.round(workSec(j, j.elapsedSec, 11))).toBe(109);
  });

  it("«Далее» нажато, воркер ещё не взял: с goAt время идёт сразу (ход системы), без goAt — стоит, как было", () => {
    const go = base({ stage: "labels", status: "queued", stages: PHASE1, komnaty: { state: "go", shownAt: at(SHOWN), goAt: at(GO) } });
    expect(workSec(go, 230)).toBeCloseTo(SHOWN + (230 - GO), 5);
    expect(workSec({ ...go, komnaty: { state: "go" } }, 230, 11)).toBe(11);
  });

  it("таблица пришла ещё раз после «Далее» (state wait): старый goAt не закрывает пауза — время снова стоит", () => {
    const again = { ...wait(), komnaty: { state: "wait" as const, shownAt: at(SHOWN), goAt: at(GO) } };
    expect(pauseOf(again)!.to).toBeNull();
  });

  it("мусор вместо момента: поле не читается — запасной путь, не NaN", () => {
    const j = exact({}, { state: "go", shownAt: "не дата", goAt: "не дата" });
    const p = pauseOf(j, 11)!;
    expect(Number.isFinite(p.from) && Number.isFinite(p.to!)).toBe(true);
    expect(p.from).toBe(11);
  });

  it("шаги берут время из той же паузы: чтение — на shownAt, «3D строится» — минус точная пауза", () => {
    const s = stepsOf(exact(), "ru");
    expect(s.find((x) => x.key === "read")!.atSec).toBe(11);
    expect(s.find((x) => x.key === "build")!.atSec).toBe(Math.floor(299.4 - (GO - SHOWN)));
    expect(s.at(-1)!.atSec).toBe(Math.floor(313.6 - (GO - SHOWN)));
  });
});

// T-try-taimer-2, п.5а (совет 101, директор router 29.11): после «Подтвердить» — шаг «Расставляем мебель · N из M»; данные — «N из M» ручки пересборки
describe("шаг «Расставляем мебель · N из M» (данные от ручки; нет данных — шага нет)", () => {
  const titlesOf = (j: JobLike, lang: "ru" | "en", f?: { done: number; total: number } | null) => stepsOf(j, lang, 11, f).map((s) => s.title);
  const states = (j: JobLike, f?: { done: number; total: number } | null) => stepsOf(j, "en", 11, f).map((s) => `${s.key}:${s.state}`);

  it("текст RU / EN с числами; в строку на телефоне", () => {
    expect(furnishTitle("ru", { done: 3, total: 8 })).toBe("Расставляем мебель · 3 из 8");
    expect(furnishTitle("en", { done: 3, total: 8 })).toBe("Placing furniture · 3 of 8");
    expect(furnishTitle("ru", { done: 12, total: 12 }).length).toBeLessThanOrEqual(34);
    expect(furnishTitle("en", { done: 99, total: 99 }).length).toBeLessThanOrEqual(34);
    expect(ETAZHI_TITLES.furnish).toEqual({ en: "Placing furniture", ru: "Расставляем мебель" });
  });

  it("мебель идёт: план готов, шаг крутится между проверкой и «Готово»; номер растёт, «Готово» ещё впереди", () => {
    expect(titlesOf(done(), "ru", { done: 3, total: 8 })).toEqual(["План получен", "Лист читается", "Таблица размеров — ваша очередь", "3D-план строится", "Ответ проверяется", "Расставляем мебель · 3 из 8", "Готово"]);
    expect(states(done(), { done: 3, total: 8 })).toEqual(["received:done", "read:done", "table:done", "build:done", "check:done", "furnish:run", "ready:next"]);
    expect(titlesOf(done(), "en", { done: 5, total: 8 })[5]).toBe("Placing furniture · 5 of 8");
    expect(states(done(), { done: 0, total: 8 })[5]).toBe("furnish:run");        // 0 из 8 — уже идёт
  });

  it("мебель расставлена (N = M): шаг закрыт и без времени, «Готово» — как у плана", () => {
    expect(states(done(), { done: 8, total: 8 })).toEqual(["received:done", "read:done", "table:done", "build:done", "check:done", "furnish:done", "ready:done"]);
    expect(stepsOf(done(), "ru", 11, { done: 8, total: 8 }).find((s) => s.key === "furnish")!.atSec).toBeNull();
  });

  it("нет данных (null, undefined, M = 0, не число): шага нет — список как раньше", () => {
    const plain = titlesOf(done(), "ru");
    for (const f of [null, undefined, { done: 0, total: 0 }, { done: 1, total: Number.NaN }]) expect(titlesOf(done(), "ru", f)).toEqual(plain);
    expect(plain).not.toContain("Расставляем мебель");
  });

  it("не удалось и ждёт таблицу: мебель не крутится / шага нет; N вне 0…M поджимается", () => {
    const failed = base({ status: "failed", stage: "done", komnaty: { state: "go" }, stages: [...PHASE1, ...PHASE2, ...WALLS] });
    expect(stepsOf(failed, "en", 11, { done: 2, total: 8 }).some((s) => s.state === "run" || s.state === "hold")).toBe(false);
    expect(states(wait(), { done: 2, total: 8 }).some((x) => x === "furnish:run")).toBe(false);
    expect(furnishTitle("ru", { done: 20, total: 8 })).toBe("Расставляем мебель · 8 из 8");
    expect(furnishTitle("en", { done: -3, total: 8 })).toBe("Placing furniture · 0 of 8");
  });

  it("прежний путь (legacy) шага мебели не получает", () => {
    expect(stepsOf(base({ reader: "legacy", status: "done", stage: "done", finishedAt: at(80), stages: [{ stage: "raster", at: at(1) }, { stage: "done", at: at(80) }] }) as JobLike, "ru", null, { done: 1, total: 4 })).toHaveLength(3);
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
