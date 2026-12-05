import { describe, expect, it } from "vitest";
import type { TrialJobView } from "@/contracts/trial";
import { ETAZHI_TITLES, etazhiTitle, pauseOf, progressOf, stepsOf, workAt, workSec, type JobLike } from "@/lib/trial/steps";
import { landingText } from "@/components/trial/landing-text";
import { textOf } from "@/lib/trial/i18n";

// T-try-taimer-shagi (владелец 29.11, TG 2361): таймер /try считает только время работы системы (загрузка → таблица, «Далее» → итог);
// пока таблица у человека — пауза. Шаги — слова владельца (30.11, TG 2331): фото плана получено → план читается → 3D-план строится → 3D-план
// сверяется с фото → готово; пункта «таблица» нет (система сама жмёт «Далее», TG 2333), «сверяется» у готового — только если проверка была. Данные — настоящее задание 43a40flN… (стадии воркера идут ДВАЖДЫ: до таблицы и после «Далее»).
const T0 = "2026-11-29T18:47:04.218Z";
const at = (sec: number) => new Date(Date.parse(T0) + sec * 1000).toISOString();
const base = (over: Partial<JobLike> = {}): JobLike => ({
  id: "x".repeat(22), status: "running", stage: "raster", stages: [], createdAt: T0, finishedAt: null, elapsedSec: 0,
  queueAhead: null, workerAlive: true, errorCode: null, resultVersion: 0, bundleVersion: 0, rebuild: null, rebuildError: null,
  reader: "etazhi", queueBusy: false, askSizes: false, listing: null, listingError: null, roomEdit: null, roomEditError: null, tourUpdate: null, secondPass: null,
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

describe("шаги: по делу системы, только реально бывшие", () => {
  const titles = (j: JobLike, lang: "ru" | "en" = "ru") => stepsOf(j, lang).map((s) => s.title);
  const st = (j: JobLike) => stepsOf(j, "en").map((s) => `${s.key}:${s.state}`);

  it("полный путь: ровно 5 пунктов словами владельца, RU и EN", () => {
    expect(titles(done())).toEqual(["Фото плана получено", "План читается", "3D-план строится", "3D-план сверяется с фото", "Готово"]);
    expect(titles(done(), "en")).toEqual(["Plan photo received", "Reading the plan", "Building the 3D plan", "Checking the 3D plan against the photo", "Ready"]);
    expect(stepsOf(done(), "en").every((s) => s.state === "done")).toBe(true);
  });

  it("пункта про таблицу («ваша очередь» / «your turn») нет ни в одном состоянии задания, ключа table нет", () => {
    const all = [done(), wait(), base(), base({ stage: "labels", stages: PHASE1 }), base({ stage: "walls", komnaty: { state: "go" }, stages: [...PHASE1, ...PHASE2, WALLS[0]!] })];
    for (const j of all) for (const lang of ["ru", "en"] as const) for (const s of stepsOf(j, lang)) {
      expect(s.key).not.toBe("table");
      expect(s.title).not.toMatch(/очередь|your turn|Таблица|Room sizes|Лист читается|Ответ проверяется|Reading the sheet|Checking the result|Plan received|План получен/);
      expect(s.sub ?? "").not.toMatch(/время не идёт|timer paused/);
    }
    expect("table" in ETAZHI_TITLES).toBe(false);
  });

  it("читается лист: первый заход крутится, остальное впереди", () => {
    expect(st(base({ stage: "labels", stages: PHASE1 }))).toEqual(["received:done", "read:run", "build:next", "check:next", "ready:next"]);
  });

  it("ждёт таблицу (показ включён): ничего не крутится, чтение готово со временем показа, «строится» впереди", () => {
    const s = stepsOf(wait(), "ru", 11);
    expect(s.map((x) => x.state)).toEqual(["done", "done", "next", "next", "next"]);
    expect(s[1]!.atSec).toBe(11);                      // план прочитан к 11-й секунде
    expect(s.every((x) => x.sub === undefined)).toBe(true);
  });

  it("система сама нажала «Далее» (показ = «Далее», пауза 0): план читается → сразу «строится», время без паузы", () => {
    const j = base({ stage: "labels", status: "queued", komnaty: { state: "go", shownAt: at(11), goAt: at(11) }, stages: PHASE1 });
    expect(pauseOf(j)).toEqual({ from: 11, to: 11 });
    expect(workSec(j, 40)).toBe(40);                   // пауза нулевая: часы идут с загрузки
    expect(st(j)).toEqual(["received:done", "read:done", "build:run", "check:next", "ready:next"]);
  });

  it("после «Далее»: строится 3D-план → проверяется → готово; времена шагов — по часам системы, без паузы", () => {
    const building = base({ stage: "labels", komnaty: { state: "go" }, stages: [...PHASE1, ...PHASE2] });
    expect(st(building)).toEqual(["received:done", "read:done", "build:run", "check:next", "ready:next"]);
    const s = stepsOf(done(), "ru", 11);
    expect(s.map((x) => x.atSec)).toEqual([0, 11, 95, 104, 109]);   // 299,4 / 307,9 / 313,6 с минус пауза 203,7 с (с 11-й по 214,7-ю), вниз; последний = таймер 109
  });

  it("«Далее» нажато, воркер ещё не взял: 3D-план уже «строится» (ход системы), хоть задание и в очереди", () => {
    const go = base({ stage: "labels", status: "queued", komnaty: { state: "go" }, stages: PHASE1 });
    expect(st(go)).toEqual(["received:done", "read:done", "build:run", "check:next", "ready:next"]);
  });

  it("идёт проверка и сборка: проверяется — крутится, потом «Готово» крутится на сборке 3D", () => {
    const checking = base({ stage: "walls", komnaty: { state: "go" }, stages: [...PHASE1, ...PHASE2, WALLS[0]!] });
    expect(st(checking)).toEqual(["received:done", "read:done", "build:done", "check:run", "ready:next"]);
    const exporting = base({ stage: "export", komnaty: { state: "go" }, stages: [...PHASE1, ...PHASE2, WALLS[0]!, WALLS[1]!] });
    expect(st(exporting)).toEqual(["received:done", "read:done", "build:done", "check:done", "ready:run"]);
  });

  it("проверки не было (нет стадии walls) — шага «3D-план сверяется с фото» у готового задания нет; без таблицы — те же пять пунктов", () => {
    const noCheck = base({ status: "done", stage: "done", finishedAt: at(60), elapsedSec: 60, komnaty: { state: "go" },
      stages: [...PHASE1, ...PHASE2, { stage: "export", at: at(50) }, { stage: "done", at: at(60) }] });
    expect(titles(noCheck, "en")).toEqual(["Plan photo received", "Reading the plan", "Building the 3D plan", "Ready"]);
    const noTable = base({ status: "done", stage: "done", finishedAt: at(80), elapsedSec: 80,
      stages: [{ stage: "raster", at: at(1) }, { stage: "walls", at: at(40) }, { stage: "done", at: at(80) }] });
    expect(titles(noTable, "en")).toEqual(["Plan photo received", "Reading the plan", "Building the 3D plan", "Checking the 3D plan against the photo", "Ready"]);
  });

  it("проверка формы плана нейросетью (стадия repair, T-20261130-proverka-gpt): у шага «сверяется» пометка «Проверяем план…» / «Checking the plan…»; на walls и export её нет", () => {
    const repair = base({ stage: "repair", komnaty: { state: "go" }, stages: [...PHASE1, ...PHASE2, WALLS[0]!, { stage: "repair", at: at(300) }] });
    expect(st(repair)).toEqual(["received:done", "read:done", "build:done", "check:run", "ready:next"]);
    expect(stepsOf(repair, "ru").find((s) => s.key === "check")?.sub).toBe("Проверяем план…");
    expect(stepsOf(repair, "en").find((s) => s.key === "check")?.sub).toBe("Checking the plan…");
    expect(stepsOf(repair, "en").filter((s) => s.sub).length).toBe(1);
    const walls = base({ stage: "walls", komnaty: { state: "go" }, stages: [...PHASE1, ...PHASE2, WALLS[0]!] });
    expect(stepsOf(walls, "ru").every((s) => s.sub === undefined)).toBe(true);
    const exporting = base({ stage: "export", komnaty: { state: "go" }, stages: [...PHASE1, ...PHASE2, WALLS[0]!, { stage: "repair", at: at(300) }, { stage: "export", at: at(307.9) }] });
    expect(stepsOf(exporting, "ru").every((s) => s.sub === undefined)).toBe(true);
    expect(st(exporting)).toEqual(["received:done", "read:done", "build:done", "check:done", "ready:run"]);
  });

  it("не удалось: ничего не крутится", () => {
    expect(stepsOf(base({ status: "failed", stage: "labels", komnaty: { state: "go" }, stages: [...PHASE1, ...PHASE2] }), "en").some((s) => s.state === "run")).toBe(false);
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
      expect(etazhiTitle("check", lang)).toBe(ETAZHI_TITLES.check[lang]);
      expect(subs).not.toHaveProperty("table");
    }
  });

  it("подпись таймера — честная, не «с загрузки»", () => {
    expect(textOf("ru").wait.timerLabel).toBe("Время работы системы");
    expect(textOf("en").wait.timerLabel).toBe("System working time");
    expect(textOf("ru").wait.timerCap).toBe("работа системы");
    for (const lang of ["ru", "en"] as const) expect(textOf(lang).wait.timerLabel).not.toMatch(/с загрузки|since upload/i);
  });

  it("тексты шагов короткие: в две строки на телефоне (≤ 40 знаков)", () => {
    for (const k of Object.keys(ETAZHI_TITLES) as (keyof typeof ETAZHI_TITLES)[]) for (const lang of ["ru", "en"] as const) expect(ETAZHI_TITLES[k][lang].length).toBeLessThanOrEqual(40);
  });
});

// Второй проход «Claude рисует план заново» (T-20261205-27, владелец TG 5492): после шага постройки — «Проверяю»; если второй проход запущен — «Не получилось. Рисую 3D повторно» с временем;
// итог: заменён — зелёный шаг, не заменён — пометка «оставили первый вариант». Пока воркер этих стадий не ставит (код выкл) — список шагов прежний.
describe("второй проход: шаги «Проверяю» и «Не получилось. Рисую 3D повторно»", () => {
  const go = { state: "go" as const };
  const head: St = [...PHASE1, ...PHASE2, WALLS[0]!, { stage: "repair", at: at(300) }];
  const verifyOnly: St = [...head, { stage: "verify", at: at(303) }];
  const redrawn: St = [...verifyOnly, { stage: "redraw", at: at(310) }];
  const finish = (st: St, second: JobLike["secondPass"] = null): JobLike =>
    base({ status: "done", stage: "done", finishedAt: at(345), elapsedSec: 345, komnaty: go, secondPass: second, stages: [...st, { stage: "export", at: at(340) }, { stage: "done", at: at(345) }] });
  const st = (j: JobLike) => stepsOf(j, "en").map((s) => `${s.key}:${s.state}`);
  const step = (j: JobLike, key: string, lang: "ru" | "en" = "ru") => stepsOf(j, lang).find((s) => s.key === key);

  it("выкл (воркер стадий второго прохода не ставил): список как был — без «Проверяю» и «повторно», на каждом этапе", () => {
    const exportOnly = base({ stage: "export", komnaty: go, stages: [...head, { stage: "export", at: at(307.9) }] });
    for (const j of [done(), exportOnly, base({ stage: "repair", komnaty: go, stages: head })]) {
      const keys = stepsOf(j, "en").map((s) => s.key);
      expect(keys).not.toContain("verify");
      expect(keys).not.toContain("redraw");
    }
    expect(stepsOf(done(), "ru").map((s) => s.title)).toEqual(["Фото плана получено", "План читается", "3D-план строится", "3D-план сверяется с фото", "Готово"]);
  });

  it("идёт «Проверяю»: шаг крутится, «сверяется» готов, «повторно» ещё нет", () => {
    const j = base({ stage: "verify", komnaty: go, stages: verifyOnly });
    expect(st(j)).toEqual(["received:done", "read:done", "build:done", "check:done", "verify:run", "ready:next"]);
    expect(step(j, "verify", "ru")?.title).toBe("Проверяю");
    expect(step(j, "verify", "en")?.title).toBe("Checking");
  });

  it("второй проход запущен: «Не получилось. Рисую 3D повторно» крутится, «Проверяю» готово; RU и EN", () => {
    const j = base({ stage: "redraw", komnaty: go, stages: redrawn });
    expect(st(j)).toEqual(["received:done", "read:done", "build:done", "check:done", "verify:done", "redraw:run", "ready:next"]);
    expect(step(j, "redraw", "ru")?.title).toBe("Не получилось. Рисую 3D повторно");
    expect(step(j, "redraw", "en")?.title).toBe("Didn't work out. Redrawing the 3D");
    expect(typeof step(j, "verify")?.atSec).toBe("number");        // «Проверяю» — со временем
  });

  it("план хороший: «Проверяю» было, «повторно» нет; всё зелёное", () => {
    const j = finish(verifyOnly);
    expect(st(j)).toEqual(["received:done", "read:done", "build:done", "check:done", "verify:done", "ready:done"]);
  });

  it("второй проход заменил план: «повторно» зелёное, пометки нет, время есть", () => {
    const j = finish(redrawn, "replaced");
    expect(st(j)).toEqual(["received:done", "read:done", "build:done", "check:done", "verify:done", "redraw:done", "ready:done"]);
    expect(step(j, "redraw")?.sub).toBeUndefined();
    expect(typeof step(j, "redraw")?.atSec).toBe("number");
    expect(stepsOf(j, "ru").every((s) => s.state === "done" && s.sub === undefined)).toBe(true);
  });

  it("второй проход план не взял: у «повторно» пометка «оставили первый вариант» / «kept the first version»; ни у кого больше", () => {
    const j = finish(redrawn, "kept");
    expect(step(j, "redraw", "ru")?.sub).toBe("оставили первый вариант");
    expect(step(j, "redraw", "en")?.sub).toBe("kept the first version");
    expect(stepsOf(j, "ru").filter((s) => s.sub).length).toBe(1);
    expect(step(j, "redraw")?.state).toBe("done");
  });

  it("−контроль: итог «kept» без стадии redraw (второго прохода не было) пометку не рисует", () => {
    expect(stepsOf(finish(verifyOnly, "kept"), "ru").some((s) => s.sub)).toBe(false);
  });

  it("полоска: без второго прохода доли прежние (export = 5,5/7), со вторым — растёт repair < verify < redraw < export и не выше 0,95", () => {
    const p = (stage: JobLike["stage"], stages: St) => progressOf(base({ stage, komnaty: go, stages }));
    expect(p("export", [...head, { stage: "export", at: at(307.9) }])).toBeCloseTo(5.5 / 7, 6);
    const a = p("repair", head), b = p("verify", verifyOnly), c = p("redraw", redrawn), d = p("export", [...redrawn, { stage: "export", at: at(340) }]);
    expect(a).toBeLessThan(b);
    expect(b).toBeLessThan(c);
    expect(c).toBeLessThan(d);
    expect(d).toBeLessThanOrEqual(0.95);
  });
});
