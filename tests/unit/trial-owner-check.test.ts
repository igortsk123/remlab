import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import * as OWNER_CHECK from "@/lib/trial/owner-check";
import { etazhiBlock, trialJobView, type EtazhiBlock, type TrialJobView, type TrialMarkRow } from "@/contracts/trial";
import { ownerKeyMatches, ownerKeyParam } from "@/lib/trial/owner-key";
import { trialMarkIn, trialPlanIn } from "@/contracts/trial";
import {
  MARK_LABEL, celostnostLines, checkHref, effortLine, ispravlenoLines, listaLine, maybeWrong, okEditKey, okOwnerKey, ownerPlanHref, ownerSheetHref, ownerUluchshHref, planTitle, noteList, noteText, readerLine, resultLine, resultRoomNotes, roomNotes, savedLine, scaleSentence,
  sheetImageHref, sizeNote, startHref, tourLink, uluchshenieLine, uluchshenieTask, verdictTone, viewer3dHref,
} from "@/lib/trial/owner-check";
import { ZADANIE_VERSIYA } from "@/lib/trial/uluchsh-zadanie";
import { stepsOf, waitingNote } from "@/lib/trial/steps";

// Путь Этажей на странице /try (T-try-etazhi-1, ADR-0498): ключ владельца в адресе, строка итога, масштаб словами, шаги хода и «очередь занята».
const OWN = "K".repeat(40);
const BLOCK: EtazhiBlock = etazhiBlock.parse({
  reader: "etazhi", snapshot: { name: "20261128-0400", sha256: "cc572784ba580ec4c9a20e99148cf495d86f1b186b18126544f0f38843580ddc", date: "28.11.2026 04:00" },
  verdict: "partial", verdictText: "Две комнаты без проверки", rules: [], scale: { status: "area", lin: 0.02 }, sheetSha: "0123456789abcdef", readAt: "2026-11-28T21:00:00Z",
});
const T0 = "2026-11-28T21:00:00.000Z";
const job = (over: Partial<TrialJobView> = {}): TrialJobView => trialJobView.parse({
  id: "x".repeat(22), status: "queued", stage: "queued", stages: [], createdAt: T0, finishedAt: null, elapsedSec: 0, queueAhead: 0, workerAlive: true,
  errorCode: null, resultVersion: 0, bundleVersion: 0, rebuild: null, rebuildError: null, askSizes: false, listing: null, listingError: null,
  roomEdit: null, roomEditError: null, tourUpdate: null, secondPass: null, ask: null, reader: "etazhi", queueBusy: false, ...over,
});
const at = (sec: number) => new Date(Date.parse(T0) + sec * 1000).toISOString();

describe("строка «качество листа → размышление агента» (T-20261130-effort-po-kachestvu)", () => {
  const withE = (f: unknown): EtazhiBlock => etazhiBlock.parse({ ...BLOCK, effort: f });
  const E = { kachestvo: "плохой", prichina: "фото", effort: "xhigh", istochnik: "pravilo" };
  it("поля нет — строки нет (агента не было)", () => {
    expect(BLOCK.effort).toBeUndefined();
    expect(effortLine(BLOCK)).toBeNull();
  });
  it("три вердикта → слова и уровень, по-русски и по-английски", () => {
    expect(effortLine(withE(E))).toBe("Качество листа: плохой (фото) → размышление: xhigh (предмаксимальный)");
    expect(effortLine(withE(E), "en")).toBe("Sheet quality: bad (a photo) → reasoning: xhigh (near-max)");
    expect(effortLine(withE({ kachestvo: "граница", prichina: "под углом", effort: "high", istochnik: "pravilo" }))).toBe("Качество листа: пограничный (под углом) → размышление: высокий");
    expect(effortLine(withE({ kachestvo: "граница", prichina: "под углом", effort: "high", istochnik: "pravilo" }), "en")).toBe("Sheet quality: borderline (at an angle) → reasoning: high");
    expect(effortLine(withE({ kachestvo: "хороший", prichina: "", effort: "medium", istochnik: "pravilo" }))).toBe("Качество листа: хороший → размышление: средний");
    expect(effortLine(withE({ kachestvo: "хороший", prichina: "", effort: "medium", istochnik: "pravilo" }), "en")).toBe("Sheet quality: good → reasoning: medium");
  });
  it("оценка упала, ручной уровень, правило выключено — честно в строке", () => {
    expect(effortLine(withE({ kachestvo: "нет", prichina: "", effort: "xhigh", istochnik: "net_ocenki" }))).toBe("Качество листа: не оценён → размышление: xhigh (предмаксимальный) (оценка не получилась — взят запас)");
    expect(effortLine(withE({ ...E, perekryto: "low" }), "en")).toBe("Sheet quality: bad (a photo) → reasoning: xhigh (near-max); manual setting “low” overridden by the rule");
    expect(effortLine(withE({ kachestvo: "плохой", prichina: "фото", effort: "high", istochnik: "env" }))).toBe("Качество листа: плохой (фото) → размышление: высокий (задано вручную, правило выключено)");
    expect(effortLine(withE({ kachestvo: "хороший", prichina: "", effort: "medium", istochnik: "umolchanie" }), "en")).toBe("Sheet quality: good → reasoning: medium (rule off, default level)");
  });
  it("подписи всех пяти уровней (T-20261130-podpis-effort, TG 2710/2713): «максимум» — только max, xhigh — предмаксимальный", () => {
    const want: Record<string, [string, string]> = {
      low: ["низкий", "low"], medium: ["средний", "medium"], high: ["высокий", "high"],
      xhigh: ["xhigh (предмаксимальный)", "xhigh (near-max)"], max: ["max (максимум)", "max (maximum)"],
    };
    for (const [lvl, [ru, en]] of Object.entries(want)) {
      const e = withE({ ...E, effort: lvl });
      expect(effortLine(e)).toBe(`Качество листа: плохой (фото) → размышление: ${ru}`);
      expect(effortLine(e, "en")).toBe(`Sheet quality: bad (a photo) → reasoning: ${en}`);
    }
    // −контроль: у xhigh слов «максимум»/«maximum» нет; у max — есть
    expect(effortLine(withE(E))).not.toMatch(/максимум|maximum/);
    expect(effortLine(withE(E), "en")).not.toMatch(/maximum/);
    expect(effortLine(withE({ ...E, effort: "max" }))).toMatch(/максимум/);
  });
  it("схема: уровень только из списка агента; незнакомое слово вердикта не роняет страницу", () => {
    expect(etazhiBlock.safeParse({ ...BLOCK, effort: { ...E, effort: "ultra" } }).success).toBe(false);
    expect(etazhiBlock.safeParse({ ...BLOCK, effort: { ...E, kachestvo: "" } }).success).toBe(false);
    expect(effortLine(withE({ ...E, kachestvo: "новый", prichina: "что-то" }), "en")).toBe("Sheet quality: новый (что-то) → reasoning: xhigh (near-max)");
  });
});

describe("строка «лист для модели» на Э4 (T-20261130-risuyushchij-v5, TG 2671/2680)", () => {
  const withL = (f: unknown): EtazhiBlock => etazhiBlock.parse({ ...BLOCK, lista: f });
  const L = { razmerDo: [1184, 1417], razmerPosle: [2152, 2576], k: 1.818, pochemu: "prokhody", maska: "ok", p10Do: 6, p10Posle: 11, kontrast: true };
  it("поля нет — строки нет (агента не было / прежний раннер)", () => {
    expect(BLOCK.lista).toBeUndefined();
    expect(listaLine(BLOCK)).toBeNull();
  });
  it("узкие проходы: размер до → после, p10 до → после, во сколько и почему, контраст — по-русски и по-английски", () => {
    expect(listaLine(withL(L))).toBe("Лист для модели: 1184×1417 → 2152×2576, ×1,82 (узкие проходы между стенами); узкий проход (p10) 6 → 11 т.; контраст поднят");
    expect(listaLine(withL(L), "en")).toBe("Sheet for the model: 1184×1417 → 2152×2576, ×1.82 (narrow passages between walls); narrowest passages (p10) 6 → 11 px; contrast raised");
  });
  it("мелкий лист (правило 800), маска стен пуста, не трогали, контраст не менялся — честно в строке", () => {
    const small = { razmerDo: [231, 217], razmerPosle: [800, 752], k: 3.463, pochemu: "maloe", maska: "pusta", p10Do: null, p10Posle: null, kontrast: true };
    expect(listaLine(withL(small))).toBe("Лист для модели: 231×217 → 800×752, ×3,46 (лист меньше 800 точек по длинной стороне); маска стен пуста — проходы не мерили; контраст поднят");
    expect(listaLine(withL(small), "en")).toBe("Sheet for the model: 231×217 → 800×752, ×3.46 (the sheet is under 800 px on its long side); wall mask is empty — passages not measured; contrast raised");
    const same = { razmerDo: [832, 879], razmerPosle: [832, 879], k: 1, pochemu: "ne_trogali", maska: "ok", p10Do: 155, p10Posle: 155, kontrast: false };
    expect(listaLine(withL(same))).toBe("Лист для модели: 832×879 → 832×879 (не увеличивали: лист не мелкий, проходы не узкие); узкий проход (p10) 155 → 155 т.; контраст не менялся");
    expect(listaLine(withL(same), "en")).toBe("Sheet for the model: 832×879 → 832×879 (left as is: the sheet is not small and the passages are not narrow); narrowest passages (p10) 155 → 155 px; contrast unchanged");
  });
  it("схема: причина только из списка, размер — пара чисел, k ≤ 8", () => {
    expect(etazhiBlock.safeParse({ ...BLOCK, lista: { ...L, pochemu: "ещё" } }).success).toBe(false);
    expect(etazhiBlock.safeParse({ ...BLOCK, lista: { ...L, razmerDo: [1184] } }).success).toBe(false);
    expect(etazhiBlock.safeParse({ ...BLOCK, lista: { ...L, k: 9 } }).success).toBe(false);
  });
});

describe("строки «Исправлено кодом» на Э4 (T-20261130-dver-balkona, TG 2730/2732)", () => {
  const withI = (f: unknown): EtazhiBlock => etazhiBlock.parse({ ...BLOCK, ispravleno: f });
  it("поля нет / пусто — строк нет", () => {
    expect(BLOCK.ispravleno).toBeUndefined();
    expect(ispravlenoLines(BLOCK)).toEqual([]);
    expect(ispravlenoLines(withI([]), "en")).toEqual([]);
  });
  it("дверь балкона: справа / слева от окна, посередине; RU и EN; лоджия — своим словом", () => {
    expect(ispravlenoLines(withI([{ chto: "dver_balkona", storona: "right", komnata: "Балкон" }]))).toEqual(["Исправлено кодом: дверь на балкон добавлена справа от окна (не было ни одной)"]);
    expect(ispravlenoLines(withI([{ chto: "dver_balkona", storona: "right", komnata: "Балкон" }]), "en")).toEqual(["Fixed by code: balcony door added to the right of the window (there was none)"]);
    expect(ispravlenoLines(withI([{ chto: "dver_balkona", storona: "left", komnata: "Лоджия" }]))).toEqual(["Исправлено кодом: дверь на лоджию добавлена слева от окна (не было ни одной)"]);
    expect(ispravlenoLines(withI([{ chto: "dver_balkona", storona: "left", komnata: "Лоджия" }]), "en")).toEqual(["Fixed by code: loggia door added to the left of the window (there was none)"]);
    expect(ispravlenoLines(withI([{ chto: "dver_balkona", storona: "middle" }]))).toEqual(["Исправлено кодом: дверь на балкон добавлена посередине стены (окна рядом нет) (не было ни одной)"]);
  });
  it("два балкона — две строки; схема: только известное исправление и сторона", () => {
    expect(ispravlenoLines(withI([{ chto: "dver_balkona", storona: "right" }, { chto: "dver_balkona", storona: "left" }]))).toHaveLength(2);
    expect(etazhiBlock.safeParse({ ...BLOCK, ispravleno: [{ chto: "stena", storona: "right" }] }).success).toBe(false);
    expect(etazhiBlock.safeParse({ ...BLOCK, ispravleno: [{ chto: "dver_balkona", storona: "up" }] }).success).toBe(false);
  });
});

describe("строки «Целостность плана» (T-20261130-celostnost-plana, TG 2857, совет 132)", () => {
  const withC = (f: unknown): EtazhiBlock => etazhiBlock.parse({ ...BLOCK, celostnost: f });
  it("поля нет / пусто — строк нет", () => {
    expect(BLOCK.celostnost).toBeUndefined();
    expect(celostnostLines(BLOCK)).toEqual([]);
    expect(celostnostLines(withC([]), "en")).toEqual([]);
  });
  it("дверь в пустоту: с комнатами и без (лист «не легло» — только число); RU и EN", () => {
    expect(celostnostLines(withC([{ kod: "dver_v_pustotu", n: 2, komnaty: ["Коридор", "Кухня"] }]))).toEqual(["Целостность плана: двери в пустоту: 2 (рядом «Коридор», «Кухня»)"]);
    expect(celostnostLines(withC([{ kod: "dver_v_pustotu", n: 2, komnaty: ["Коридор", "Кухня"] }]), "en")).toEqual(["Plan integrity: doors into nothing: 2 (next to “Коридор”, “Кухня”)"]);
    expect(celostnostLines(withC([{ kod: "dver_v_pustotu", n: 9 }]))).toEqual(["Целостность плана: двери в пустоту: 9"]);
    expect(celostnostLines(withC([{ kod: "dver_v_pustotu", n: 9 }]), "en")).toEqual(["Plan integrity: doors into nothing: 9"]);
  });
  it("остальные виды: по строке на вид, у контура — стены; все RU и EN", () => {
    const all = withC([
      { kod: "nalozhenie", n: 1, komnaty: ["Кухня", "Комната"] }, { kod: "samoperesechenie", n: 1, komnaty: ["Комната"] }, { kod: "proyom_za_stenoj", n: 1 },
      { kod: "proyomy_nalezayut", n: 2 }, { kod: "kontur_ne_zamknut", n: 1, steny: ["w_top", "w_right"] },
    ]);
    expect(celostnostLines(all)).toEqual([
      "Целостность плана: комнаты налезают друг на друга, пар: 1 («Кухня», «Комната»)",
      "Целостность плана: контур комнаты пересекает сам себя, комнат: 1 («Комната»)",
      "Целостность плана: проёмы вылезли за конец своей стены: 1",
      "Целостность плана: проёмы одной стены налезают друг на друга: 2",
      "Целостность плана: наружные стены не замыкают контур (внутренние стены на внешнем краю: w_top, w_right)",
    ]);
    expect(celostnostLines(all, "en")).toHaveLength(5);
    expect(celostnostLines(all, "en").every((t) => t.startsWith("Plan integrity: "))).toBe(true);
    expect(celostnostLines(withC([{ kod: "kontur_ne_zamknut", n: 1 }]))).toEqual(["Целостность плана: наружные стены не замыкают контур"]);
  });
  it("схема: только известный вид, n ≥ 1, не больше 8 комнат", () => {
    expect(etazhiBlock.safeParse({ ...BLOCK, celostnost: [{ kod: "koridor_uzkij", n: 1 }] }).success).toBe(false);
    expect(etazhiBlock.safeParse({ ...BLOCK, celostnost: [{ kod: "nalozhenie", n: 0 }] }).success).toBe(false);
    expect(etazhiBlock.safeParse({ ...BLOCK, celostnost: [{ kod: "nalozhenie", n: 1, komnaty: Array.from({ length: 9 }, (_, i) => `К${i}`) }] }).success).toBe(false);
  });
});

describe("строка улучшателя на Э4 (T-try-S3, часть 2)", () => {
  const U = { chitali: "ishodnik+uluchshennoe", versiya: ZADANIE_VERSIYA, md5: "ed5492ed", W: 400, H: 300, snapshotP: "20261129-1520-uluchsh-P", stroka: "Строка Б.", ploshchad: "Общая площадь квартиры: 41,5 м²" } as const;
  const withU = (u: unknown): EtazhiBlock => etazhiBlock.parse({ ...BLOCK, uluchshenie: u });
  it("поля нет — строки нет (улучшателя не было, прежний путь)", () => {
    expect(BLOCK.uluchshenie).toBeUndefined();
    expect(uluchshenieLine(BLOCK)).toBeNull();
  });
  it("читали исходник + улучшенное / только исходник с причиной словами", () => {
    expect(uluchshenieLine(withU(U))).toBe("читали: исходник + улучшенное");
    expect(uluchshenieLine(withU({ chitali: "ishodnik", versiya: "A9d", why: "chertezh" }))).toBe("читали: только исходник — улучшенная схема не прошла проверку чертежа");
    expect(uluchshenieLine(withU({ chitali: "ishodnik", versiya: "A9d", why: "vremya" }))).toBe("читали: только исходник — улучшение не успело за 3 минуты");
    expect(uluchshenieLine(withU({ chitali: "ishodnik", versiya: "A9d" }))).toBe("читали: только исходник");
    expect(uluchshenieLine(withU({ chitali: "ishodnik", versiya: "A9d", why: "новая_причина" }))).toBe("читали: только исходник — новая_причина");   // неизвестный код — как есть
  });
  it("«Посмотреть задание»: задание версии с размером листа, строка площади, строка Б; чужая версия — null", () => {
    const t = uluchshenieTask(withU(U).uluchshenie!);
    expect(t).toContain(`версия ${ZADANIE_VERSIYA} (md5 ed5492ed)`);
    expect(t).toContain('viewBox="0 0 400 300"');
    expect(t).not.toContain("{W}");
    expect(t).toContain("Общая площадь квартиры: 41,5 м²");
    expect(t).toContain("строка Б, снимок 20261129-1520-uluchsh-P):\nСтрока Б.");
    expect(uluchshenieTask(withU({ chitali: "ishodnik", versiya: "A8" }).uluchshenie!)).toBeNull();
  });
  it("контракт: лишнее/битое не принимает", () => {
    expect(etazhiBlock.safeParse({ ...BLOCK, uluchshenie: { chitali: "что-то", versiya: "A9d" } }).success).toBe(false);
    expect(etazhiBlock.safeParse({ ...BLOCK, uluchshenie: { chitali: "ishodnik", versiya: "A9d", md5: "ZZ" } }).success).toBe(false);
    expect(etazhiBlock.safeParse({ ...BLOCK, uluchshenie: { chitali: "ishodnik", versiya: "A9d", stroka: "я".repeat(1501) } }).success).toBe(false);
  });
  it("улучшенный лист — по ключу владельца", () => {
    expect(ownerUluchshHref("id1", OWN)).toBe(`/api/trial/id1/uluchsh/image?o=${OWN}`);
  });
});

describe("ключ владельца в адресе", () => {
  it("верный ключ открывает, чужой/короткий/без настроенного — нет; из адреса берётся только правильной формы", () => {
    const env = { TRIAL_OWN_KEY: OWN } as unknown as NodeJS.ProcessEnv;
    expect(ownerKeyMatches(OWN, env)).toBe(true);
    expect(ownerKeyMatches("L".repeat(40), env)).toBe(false);
    expect(ownerKeyMatches(OWN, {} as NodeJS.ProcessEnv)).toBe(false);
    expect(ownerKeyMatches("K".repeat(31), { TRIAL_OWN_KEY: "K".repeat(31) } as unknown as NodeJS.ProcessEnv)).toBe(false);   // ключ короче 32 знаков — пропуска нет
    expect(ownerKeyParam(`http://x/try/a/check?o=${OWN}`)).toBe(OWN);
    expect(ownerKeyParam("http://x/try/a/check?o=bad key")).toBeNull();
    expect(ownerKeyParam("http://x/try/a/check")).toBeNull();
  });
  it("формы ключей и адреса страницы проверки", () => {
    const k = "a".repeat(22);
    expect(okOwnerKey(OWN) && !okOwnerKey("short") && !okOwnerKey(null)).toBe(true);
    expect(okEditKey(k) && !okEditKey(k + "x") && !okEditKey(undefined)).toBe(true);
    expect(checkHref("id1", OWN, k)).toBe(`/try/id1/check?o=${OWN}&k=${k}`);
    expect(checkHref("id1", OWN, "bad")).toBe(`/try/id1/check?o=${OWN}`);
    expect(sheetImageHref("id1", k)).toBe(`/try/id1/tour/source?k=${k}`);
    expect(tourLink("id1", k)).toBe(`/try/id1/tour?lang=ru&k=${k}`);
  });
});

describe("строка итога", () => {
  it("читатель, снимок с датой и началом контрольной суммы, лист", () => {
    expect(readerLine(BLOCK)).toBe("Прочитано путём Этажей · снимок 20261128-0400 от 28.11.2026 04:00 · контрольная сумма cc572784… · лист 01234567…");
  });
  it("тон по исходу сторожа", () => {
    expect([verdictTone("ready"), verdictTone("partial"), verdictTone("fix"), verdictTone("refused")]).toEqual(["ok", "warn", "warn", "bad"]);
  });
  it("масштаб: подтверждён по площади — размеры примерные; иначе честно «не подтверждён» и метров нет, типовой масштаб не подставляется", () => {
    const base = { ppm: 0.5, inliers: 0, n: 0 };
    expect(scaleSentence({ ...base, status: "area", areaM2: 54.3, areaSrc: "both" })).toMatchObject({ ok: true, text: expect.stringContaining("лист и объявление сошлись") });
    const mism = scaleSentence({ ...base, ppm: null, status: "not_verified", areaM2: 54 });
    expect(mism.ok).toBe(false);
    expect(mism.text).toMatch(/не подтверждён.*не сошлась.*Размеры в метрах не показываем/);
    expect(scaleSentence({ ...base, ppm: null, status: "not_verified" })).toMatchObject({ ok: false, text: expect.stringMatching(/нет общей площади/) });
  });
  it("«сохранено»: кнопка, комментарий (обрезан), время по Лондону", () => {
    const m: TrialMarkRow = { id: 1, jobId: "j", mark: "fix", comment: "кухня " + "я".repeat(200), createdAt: "2026-11-28T21:05:00.000Z", sheetSha: "a", reader: "etazhi",
      snapshot: null, snapshotSha: null, verdict: null, rules: [] };
    const s = savedLine(m);
    expect(s).toMatch(/^Сохранено: нужна правка — «кухня я+…» · 28 ноября, 21:05 \(Лондон\)$/);
    expect(savedLine({ ...m, mark: "build", comment: "" })).toBe("Сохранено: можно строить · 28 ноября, 21:05 (Лондон)");
  });
});

describe("ход при чтении путём Этажей", () => {
  it("шаги (слова владельца 30.11): фото получено → план читается → 3D строится → сверяется с фото → готово; прежний путь — прежние три", () => {
    expect(stepsOf(job(), "ru").map((s) => s.title)).toEqual(["Фото плана получено", "План читается", "3D-план строится", "3D-план сверяется с фото", "Готово"]);
    expect(stepsOf(job({ reader: "legacy" }), "ru")).toHaveLength(3);
  });
  it("состояния: в очереди — читается впереди; labels — читается; walls — сверяется; готово — все готовы", () => {
    const st = (j: TrialJobView) => stepsOf(j, "en").map((s) => s.state);
    expect(st(job())).toEqual(["done", "next", "next", "next", "next"]);
    expect(st(job({ status: "running", stage: "labels", stages: [{ stage: "raster", at: at(2) }, { stage: "labels", at: at(9) }] }))).toEqual(["done", "run", "next", "next", "next"]);
    expect(st(job({ status: "running", stage: "walls", stages: [{ stage: "raster", at: at(2) }, { stage: "walls", at: at(80) }] }))).toEqual(["done", "done", "done", "run", "next"]);
    expect(st(job({ status: "done", stage: "done", finishedAt: at(120), stages: [{ stage: "raster", at: at(2) }, { stage: "walls", at: at(80) }, { stage: "done", at: at(120) }] })))
      .toEqual(["done", "done", "done", "done", "done"]);
  });
  it("«очередь занята» — только у ждущего задания при читателе etazhi; не «машина выключена»", () => {
    expect(waitingNote(job({ queueBusy: true }), "ru")).toMatch(/^Очередь занята, результат позже/);
    expect(waitingNote(job({ queueBusy: true }), "en")).toMatch(/queue is full/);
    expect(waitingNote(job({ queueBusy: true, workerAlive: false }), "ru")).toMatch(/^Очередь занята/);
    expect(waitingNote(job({ queueBusy: true, reader: "legacy" }), "ru")).not.toMatch(/Очередь занята/);
    expect(waitingNote(job({ status: "running" }), "ru")).toMatch(/агент/);
  });
});

describe("страница итога Э4 (С1): строка итога, пометка размера, 3D, learn", () => {
  it("строка итога бытовыми словами; номер записи — если есть", () => {
    expect(resultLine({ ...BLOCK, verdict: "ready" }, 2381)).toBe("Прочитано, проверка прошла · запись № 2381");
    expect(resultLine(BLOCK)).toBe("Прочитано, проверено частично");
    expect(resultLine({ ...BLOCK, verdict: "refused" }, null)).toBe("Лист не прочитан");
  });
  it("план не прошёл проверку — не прячем, пометка «возможно неверно» словами сторожа (TG 2037)", () => {
    expect(maybeWrong({ ...BLOCK, verdict: "ready" })).toBeNull();
    expect(maybeWrong(BLOCK)).toBe("Возможно неверно: Две комнаты без проверки.");
    expect(maybeWrong({ ...BLOCK, verdict: "fix", verdictText: "", rules: [{ code: "П3", text: "у кухни нет входа" }] })).toBe("Возможно неверно: у кухни нет входа.");
    expect(maybeWrong({ ...BLOCK, verdict: "fix", verdictText: "Нет входа." })).toBe("Возможно неверно: Нет входа.");
  });
  it("«размер не сходится» — только когда площадь есть и не сошлась", () => {
    expect(sizeNote({ status: "listing", ppm: 50, inliers: 0, n: 0, areaM2: 61 })).toMatch(/^Размер не сходится с вашими цифрами: общая площадь 61 м²/);
    expect(sizeNote({ status: "area", ppm: 50, inliers: 0, n: 0, areaM2: 61 })).toBeNull();
    expect(sizeNote({ status: "not_verified", ppm: 50, inliers: 0, n: 0 })).toBeNull();
    // «пока нет: правка стен» снята (T-20261130-2d-otkat): тяга стены сохраняется на сервере (S4, живая проверка на стенде 30.11)
    expect(Object.keys(OWNER_CHECK)).not.toContain("PENDING_TEXT");
    expect(readFileSync("components/trial/OwnerCheck.tsx", "utf8")).not.toContain("check-soon");
  });
  it("адреса листа, плана и просмотрщика — с ключом владельца; просмотрщику — полный адрес плана", () => {
    expect(ownerSheetHref("id1", OWN)).toBe(`/api/trial/id1/sheet?o=${OWN}`);
    expect(ownerPlanHref("id1", OWN)).toBe(`/api/trial/id1/plan?o=${OWN}&lang=ru`);
    expect(ownerPlanHref("id1", OWN, "en")).toBe(`/api/trial/id1/plan?o=${OWN}&lang=en`);
    const v = viewer3dHref("https://remont-lab.online", "id1", OWN);
    expect(v.startsWith("/vendor/planwalk/planwalk.html?plan=")).toBe(true);
    expect(new URL(v, "https://x").searchParams.get("plan")).toBe(`https://remont-lab.online/api/trial/id1/plan?o=${OWN}&lang=ru`);
    expect([planTitle("ru"), planTitle("en")]).toEqual(["План квартиры", "Apartment plan"]);   // заголовок плана в просмотрщике (директор 29.11)
    expect(startHref(OWN)).toBe(`/try?lang=ru&o=${OWN}`);
  });
  it("learn: подпись, без комментария — отказ; прежние виды — как были", () => {
    expect(MARK_LABEL.learn).toBe("Общий комментарий");
    expect(trialMarkIn.safeParse({ mark: "learn", comment: "  " }).success).toBe(false);
    expect(trialMarkIn.safeParse({ mark: "learn", comment: "два окна" }).success).toBe(true);
    expect(trialMarkIn.safeParse({ mark: "build" }).success).toBe(true);
    const m = { id: 1, jobId: "j", mark: "learn", comment: "два окна", createdAt: T0, sheetSha: "s", reader: "etazhi", snapshot: null, snapshotSha: null, verdict: null, rules: [] } as TrialMarkRow;
    expect(savedLine(m)).toContain("общий комментарий");
  });
  it("план от воркера: только plan.v1 с этажами и стенами", () => {
    const plan = { version: 1, levels: [{ id: "L1", walls: [{ a: [0, 0], b: [1, 0] }], extra: 1 }], meta: { x: 1 } };
    const ok = trialPlanIn.safeParse({ id: "a", plan });
    expect(ok.success && ok.data.plan).toEqual(plan);                                   // лишние поля просмотрщика не срезаются
    expect(trialPlanIn.safeParse({ id: "a", plan: { version: 2, levels: plan.levels } }).success).toBe(false);
    expect(trialPlanIn.safeParse({ id: "a", plan: { version: 1, levels: [] } }).success).toBe(false);
    expect(trialPlanIn.safeParse({ id: "a", plan: { version: 1, levels: [{ id: "L1", walls: [] }] } }).success).toBe(false);
  });
});

describe("пометки комнат Э4: правки человека и сверка С5 (T-plan-ruki)", () => {
  it("уложено — серая, не уложилось и сверка — жёлтые; порядок комнат; у комнаты сперва правка", () => {
    const rooms = [
      { id: "p0-r0", name: "Комната 2", ruki: { status: "primeneno", bylo: 4.33, pole: "dlina", tekst: "по вашим цифрам (на плане было 4,33 м)" } },
      { id: "p0-r1", name: "Кухня" },
      { id: "p0-r2", name: "Санузел", ruki: { status: "ne_ulozhilos", tekst: "ваш размер 2,4 м не получилось уложить: стена наружная, её не двигаем — поправьте" },
        sverka: { tekst: "площадь не сходится с листом: 4,1 м² против 3,2 м²" } },
      { id: "p0-r3", name: "Комната 1", sverka: { tekst: "размер не сходится с листом: 3,6 м против 2,73 м", pometki: [] } },
    ];
    expect(roomNotes(rooms)).toEqual([
      { id: "p0-r0", name: "Комната 2", tone: "grey", text: "по вашим цифрам (на плане было 4,33 м)" },
      { id: "p0-r2", name: "Санузел", tone: "yellow", text: "ваш размер 2,4 м не получилось уложить: стена наружная, её не двигаем — поправьте" },
      { id: "p0-r2", name: "Санузел", tone: "yellow", text: "площадь не сходится с листом: 4,1 м² против 3,2 м²" },
      { id: "p0-r3", name: "Комната 1", tone: "yellow", text: "размер не сходится с листом: 3,6 м против 2,73 м" },
    ]);
  });
  it("старое задание без полей, пустой текст, чужой статус и мусор — без пометок", () => {
    expect(roomNotes(undefined)).toEqual([]);
    expect(roomNotes([{ id: "p0-r0", name: "А" }, null, 7, "x", [1]])).toEqual([]);
    expect(roomNotes([{ id: "p0-r0", ruki: { status: "primeneno", tekst: null } }, { id: "p0-r1", ruki: { status: "sovpalo", tekst: "x" } }, { id: "p0-r2", sverka: { tekst: "  " } }])).toEqual([]);
  });
  it("весь результат (все этажи) для ручки итога; ответ ручки — только целые пометки (совет 107 § 1)", () => {
    const g = { id: "p0-r0", name: "Комната 2", ruki: { status: "primeneno", tekst: "по вашим цифрам (на плане было 4,33 м)" } };
    const y = { id: "p1-r0", name: "Кухня", sverka: { tekst: "площадь не сходится с листом: 4,1 м² против 3,2 м²" } };
    const all = resultRoomNotes({ panels: [{ rooms: [g, { id: "p0-r1" }] }, { rooms: [y] }, null, { rooms: 5 }] });
    expect(all.map((n) => [n.id, n.tone])).toEqual([["p0-r0", "grey"], ["p1-r0", "yellow"]]);
    expect(resultRoomNotes(null)).toEqual([]);
    expect(resultRoomNotes({ panels: "x" })).toEqual([]);
    expect(noteList(all)).toEqual(all);
    expect(noteList([{ id: "a", name: "", tone: "red", text: "x" }, { tone: "grey", text: " " }, null, { tone: "yellow", text: "t" }]))
      .toEqual([{ id: "", name: "", tone: "yellow", text: "t" }]);
    expect(noteList(undefined)).toEqual([]);
  });
  it("EN: tekst_en правки и сверки едет до страницы; при EN — он, у старых заданий без него — русский (plan-ruki.json:teksty_en)", () => {
    const rooms = [{ id: "p0-r0", name: "Кухня", ruki: { status: "primeneno", tekst: "по вашим цифрам (на плане было 4,05 м)", tekst_en: "per your figures (the plan had 4.05 m)" },
      sverka: { tekst: "площадь не сходится с листом: 4,1 м² против 3,2 м²", tekst_en: " " } }];
    const ns = noteList(resultRoomNotes({ panels: [{ rooms }] }));
    expect(ns.map((n) => n.textEn)).toEqual(["per your figures (the plan had 4.05 m)", undefined]);
    expect(ns.map((n) => noteText(n, "en"))).toEqual(["per your figures (the plan had 4.05 m)", "площадь не сходится с листом: 4,1 м² против 3,2 м²"]);
    expect(ns.map((n) => noteText(n, "ru"))).toEqual(["по вашим цифрам (на плане было 4,05 м)", "площадь не сходится с листом: 4,1 м² против 3,2 м²"]);
  });
});
