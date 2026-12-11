// Очередь «Доработать» на этажах (план etazhi-dorabotka-01, T-20261208-23; решения и версии листа — T-20261208-43). Листы этажей — папки
// пачки на DEV, а не задания /try, поэтому очередь лёгкая, файлами: по json на задание в томе пробы (`<TRIAL_DIR>/etazhi-dorabotka/`;
// чистка пробы эту папку не трогает), рядом `listy/` — какая версия листа показана.
// Воркер DEV забирает задание сам (`/api/etazhi/dorabotka/worker`, тот же Bearer, что у воркера /try).
// Приложение одно, поэтому всё, что читает и пишет очередь, идёт по очереди промисов в процессе.
// Выключатель: ETAZHI_DORABOTKA=1; без него ручки отвечают 404.

import { promises as fs } from "node:fs";
import path from "node:path";
import { dorabotkaPlan1, dorabotkaSlug, type DorabotkaIn, type DorabotkaPlan1, type DorabotkaPlan1In, type DorabotkaPravka, type DorabotkaReshenieIn, type DorabotkaRuchnaya, type DorabotkaWorkerIn } from "@/contracts/etazhi-dorabotka";
import CFG from "@/lib/etazhi/dorabotka.json";
import { randomToken, TOKEN_RE } from "@/lib/token";
import { trialDir } from "@/lib/trial/config";
import { opisanie, pravit } from "@/lib/etazhi/ruchnaya-pravka";

export const dorabotkaOn = (env: Record<string, string | undefined> = process.env): boolean => env.ETAZHI_DORABOTKA === "1";

export const znakomayaStranica = (stranica: string): boolean => Object.prototype.hasOwnProperty.call(CFG.stranicy, stranica);

export type DorabotkaStatus = "queued" | "running" | "done" | "failed" | "cancelled";
export type Reshenie = "ostavleno" | "otmeneno" | null;
export type Zadanie = Omit<DorabotkaIn, "request_id"> & {
  id: string;
  requestId: string;
  status: DorabotkaStatus;
  createdAt: string;
  updatedAt: string;
  attempts: number;
  lease: string | null;
  leaseUntil: number | null;
  prichina: string | null;
  itog: (Omit<Extract<DorabotkaWorkerIn, { ishod: "gotovo" }>, "ishod" | "id" | "lease"> & {
    /** Ручная версия (название/площадь): накопленные правки комнат и версия, чей тур лежит в основе (null — файл тура на странице). */
    pravki?: DorabotkaPravka[]; tur_ot?: number | null;
  }) | null;
  /** Что человек решил по запросу; null — ещё не решал. */
  reshenie: Reshenie;
  /** Итог принят кнопкой «Доработать ещё». */
  peredNovoj: boolean;
  /** Кто поставил: вход один — ссылка владельца. */
  kto: string;
  /** Ручная правка названия/площади (без нейросети): в потолки запросов не входит. */
  ruchnaya?: boolean;
};
export type Limit = "limit_hour" | "limit_day" | null;

const dir = (env = process.env) => path.join(trialDir(env), "etazhi-dorabotka");
/** `__` не встречается в именах страниц и листов (контракт) — пара читается однозначно. */
const putLista = (stranica: string, list: string) => path.join(dir(), "listy", `${stranica}__${list}.json`);

let hvost: Promise<unknown> = Promise.resolve();
function poOcheredi<T>(fn: () => Promise<T>): Promise<T> {
  const r = hvost.then(fn, fn);
  hvost = r.catch(() => undefined);
  return r;
}

async function zapisatFajl(put: string, data: unknown): Promise<void> {
  await fs.mkdir(path.dirname(put), { recursive: true });
  await fs.writeFile(`${put}.part`, JSON.stringify(data), "utf8");
  await fs.rename(`${put}.part`, put);
}
const zapisat = (z: Zadanie) => zapisatFajl(path.join(dir(), `${z.id}.json`), z);

async function prochitat(id: string): Promise<Zadanie | null> {
  if (!TOKEN_RE.test(id)) return null;
  try {
    return JSON.parse(await fs.readFile(path.join(dir(), `${id}.json`), "utf8")) as Zadanie;
  } catch {
    return null;
  }
}

const idyot = (z: Zadanie): boolean => z.status === "queued" || z.status === "running";
/** Запрос ещё ждёт человека: идёт, готов или сорвался, а решения нет. */
const nereshen = (z: Zadanie): boolean => !z.reshenie && z.status !== "cancelled";
/** Пока такой есть, новый запрос по листу не принимаем: сорвавшийся не держит. */
const derzhit = (z: Zadanie): boolean => nereshen(z) && z.status !== "failed";
const togoZhe = (stranica: string, list: string) => (z: Zadanie): boolean => z.stranica === stranica && z.list === list;

/** Ждёт или идёт дольше `zhdat_max_s` — сбой: аренда снимается, поздний ответ воркера уже не примется. Только внутри очереди. */
async function srok(z: Zadanie, now: Date): Promise<Zadanie> {
  if (!idyot(z) || now.getTime() - Date.parse(z.createdAt) <= CFG.zhdat_max_s * 1000) return z;
  const s: Zadanie = { ...z, status: "failed", updatedAt: now.toISOString(), lease: null, leaseUntil: null, prichina: "не дождались ответа в срок" };
  await zapisat(s);
  return s;
}

/** Все задания, старые первыми, просроченные уже закрыты. Битый файл пропускается. Только внутри очереди. */
async function vse(now: Date): Promise<Zadanie[]> {
  const names = await fs.readdir(dir()).catch(() => [] as string[]);
  const out: Zadanie[] = [];
  for (const n of names) {
    if (!n.endsWith(".json")) continue;
    const z = await prochitat(n.slice(0, -5));
    if (z) out.push(await srok(z, now));
  }
  return out.sort((a, b) => a.createdAt.localeCompare(b.createdAt) || a.id.localeCompare(b.id));
}

export const zadanie = (id: string, now = new Date()): Promise<Zadanie | null> =>
  poOcheredi(async () => {
    const z = await prochitat(id);
    return z && srok(z, now);
  });

const putPlan1 = (stranica: string, list: string) => path.join(dir(), "plan1", `${stranica}__${list}.json`);
/** Потолок файла плана версии 1: план листа ≤ `plan_max_bytes`, сборка листа с панелями — в разы больше. */
export const PLAN1_MAX = 8 * 1024 * 1024;

/** Какие листы страницы уже имеют файл версии 1 — воркер докладывает только недостающие. Имена листов, без файлов-мусора. */
export async function imenaPlan1(stranica: string): Promise<string[]> {
  if (!znakomayaStranica(stranica)) return [];
  const pref = `${stranica}__`;
  const names = await fs.readdir(path.join(dir(), "plan1")).catch(() => [] as string[]);
  return names.filter((n) => n.startsWith(pref) && n.endsWith(".json")).map((n) => n.slice(pref.length, -5)).filter((l) => dorabotkaSlug.safeParse(l).success).sort();
}

/**
 * Положить план и сборку листа версии 1 (от воркера DEV, в его конвейере). Запись — целиком и атомарно (`.part` → rename), поверх прежнего:
 * лист мог быть пересобран. Чужая страница, негодное имя, форма не `dorabotkaPlan1` или размер больше потолка — отказ, файл не трогается.
 */
export async function polozhitPlan1(b: DorabotkaPlan1In): Promise<"ok" | "unknown_page" | "bad_form" | "too_big"> {
  if (!znakomayaStranica(b.stranica)) return "unknown_page";
  const data = dorabotkaPlan1.safeParse({ plan: b.plan, result: b.result });
  if (!dorabotkaSlug.safeParse(b.list).success || !data.success) return "bad_form";
  if (Buffer.byteLength(JSON.stringify(data.data)) > PLAN1_MAX) return "too_big";
  await zapisatFajl(putPlan1(b.stranica, b.list), data.data);
  return "ok";
}

/**
 * План и сборка листа версии 1 — ТОЛЬКО ЧТЕНИЕ файла `<том пробы>/etazhi-dorabotka/plan1/<страница>__<лист>.json` (его кладёт воркер DEV или оператор).
 * Нет файла, он велик, не разбирается или не той формы — null (страница оставит листу прежний вид, а не нарисует пустоту).
 */
export async function plan1(stranica: string, list: string): Promise<DorabotkaPlan1 | null> {
  if (!znakomayaStranica(stranica) || !dorabotkaSlug.safeParse(list).success) return null;     // имя листа идёт в имя файла
  try {
    const put = putPlan1(stranica, list);
    if ((await fs.stat(put)).size > PLAN1_MAX) return null;
    const r = dorabotkaPlan1.safeParse(JSON.parse(await fs.readFile(put, "utf8")));
    return r.success ? r.data : null;
  } catch {
    return null;
  }
}

/** Показанная версия листа: 1 — как на странице. */
async function tekushayaVersiya(stranica: string, list: string): Promise<number> {
  try {
    return (JSON.parse(await fs.readFile(putLista(stranica, list), "utf8")) as { tekushaya: number }).tekushaya;
  } catch {
    return 1;
  }
}
const postavitVersiyu = (stranica: string, list: string, tekushaya: number) => zapisatFajl(putLista(stranica, list), { tekushaya });

function limit(all: Zadanie[], now: Date): Limit {
  const za = (ms: number) => all.filter((z) => !z.ruchnaya && now.getTime() - Date.parse(z.createdAt) < ms).length;
  if (za(86_400_000) >= CFG.sutki_max) return "limit_day";
  return za(3_600_000) >= CFG.chas_max ? "limit_hour" : null;
}

export type Postavleno =
  | { ok: true; id: string; povtor: boolean }
  | { ok: false; error: "unknown_page" | "busy" | "stale" | "limit_hour" | "limit_day" };

export function postavit(inp: DorabotkaIn, now = new Date()): Promise<Postavleno> {
  return poOcheredi(async () => {
    if (!znakomayaStranica(inp.stranica)) return { ok: false, error: "unknown_page" };
    const all = await vse(now);
    const { request_id, ...rest } = inp;
    const lista = all.filter(togoZhe(inp.stranica, inp.list));
    const same = lista.find((z) => z.requestId === request_id);
    if (same) return { ok: true, id: same.id, povtor: true };
    if (lista.some(derzhit)) return { ok: false, error: "busy" };
    // рамка нарисована на той версии, что человек видел: пока он выделял, лист могли поменять из другой вкладки
    if (inp.baza !== (await tekushayaVersiya(inp.stranica, inp.list))) return { ok: false, error: "stale" };
    const l = limit(all, now);
    if (l) return { ok: false, error: l };
    const at = now.toISOString();
    const id = randomToken();
    await zapisat({ ...rest, id, requestId: request_id, status: "queued", createdAt: at, updatedAt: at, attempts: 0,
      lease: null, leaseUntil: null, prichina: null, itog: null, reshenie: null, peredNovoj: false, kto: "владелец" });
    return { ok: true, id, povtor: false };
  });
}

export type PostavlenaRuchnaya =
  | { ok: true; id: string; povtor: boolean; versiya: number }
  | { ok: false; error: "unknown_page" | "busy" | "stale" | "no_base" | "net_komnaty" | "net_izmeneniya" | "net_pravki" };

/**
 * Ручная правка комнаты (название и/или площадь, «Как было») — НОВАЯ версия листа сразу, без воркера и нейросети: версия N+1 = база с новой подписью,
 * прежняя версия цела, вернуть можно кнопкой «Вернуть эту» (`reshit … vernut`). База — показанная версия (`baza`): 1 — файл плана версии 1, дальше — итог оставленной доработки.
 * Тот же порядок проверок, что у `postavit`: повтор по `request_id` → занято (есть нерешённый запрос) → устарело (`baza` не показана). В потолки запросов не входит.
 */
export function postavitRuchnuyu(inp: DorabotkaRuchnaya, now = new Date()): Promise<PostavlenaRuchnaya> {
  return poOcheredi(async (): Promise<PostavlenaRuchnaya> => {
    if (!znakomayaStranica(inp.stranica)) return { ok: false, error: "unknown_page" };
    const lista = (await vse(now)).filter(togoZhe(inp.stranica, inp.list));
    const same = lista.find((z) => z.requestId === inp.request_id);
    if (same) return { ok: true, id: same.id, povtor: true, versiya: same.itog?.versiya ?? 0 };
    if (lista.some(derzhit)) return { ok: false, error: "busy" };
    if (inp.baza !== (await tekushayaVersiya(inp.stranica, inp.list))) return { ok: false, error: "stale" };
    const osn = inp.baza === 1 ? null : [...lista].reverse().find((z) => z.reshenie === "ostavleno" && z.itog?.versiya === inp.baza)?.itog ?? null;
    const sborka = inp.baza === 1 ? await plan1(inp.stranica, inp.list) : osn && { plan: osn.plan, result: osn.result };
    if (!sborka) return { ok: false, error: "no_base" };
    const { request_id, baza, stranica, list, komnata, name, ploshchad, drugie, kak_bylo } = inp;
    const r = pravit(sborka, osn?.pravki ?? [], { komnata, name, ploshchad, drugie, kak_bylo });
    if ("error" in r) return { ok: false, error: r.error };
    const versiya = Math.max(1, ...lista.map((z) => z.itog?.versiya ?? 0)) + 1;
    const at = now.toISOString();
    const id = randomToken();
    const turOt = baza === 1 ? null : osn?.tur ? baza : osn?.tur_ot ?? null;
    await zapisat({
      stranica, list, baza, uroven: null, oblast: "ves_plan", tekst: opisanie(sborka, r, komnata, kak_bylo === true), id, requestId: request_id,
      status: "done", createdAt: at, updatedAt: at, attempts: 0, lease: null, leaseUntil: null, prichina: null,
      itog: { versiya, plan: r.plan, result: r.result, bylo: { plan: sborka.plan, result: sborka.result }, vne: { n: 0, elementy: [] }, izmeneniya: r.izmeneniya,
        zametki: "", sek: 0, pravki: r.pravki, tur_ot: turOt },
      reshenie: "ostavleno", peredNovoj: false, kto: "владелец", ruchnaya: true,
    });
    await postavitVersiyu(stranica, list, versiya);
    return { ok: true, id, povtor: false, versiya };
  });
}

/** Лист для страницы: история без планов и аренды, показанная версия, исчерпанный потолок. */
export function sostoyanieLista(stranica: string, list: string, now = new Date()) {
  return poOcheredi(async () => {
    const all = await vse(now);
    const istoriya = all.filter(togoZhe(stranica, list)).map((z) => ({
      id: z.id, status: z.status, createdAt: z.createdAt, tekst: z.tekst, oblast: z.oblast, uroven: z.uroven, baza: z.baza,
      versiya: z.itog?.versiya ?? null, vne: z.itog?.izmeneniya?.filter((i) => !i.v_ramke).length ?? null,
      reshenie: z.reshenie, pered_novoj: z.peredNovoj, kto: z.kto,
      prichina: z.status === "failed" ? (z.prichina ?? "").slice(0, 200) : null,   // страница переводит её в слова (`prichinaOtkaza`); сырой текст не показывает
    }));
    return { istoriya, tekushaya: await tekushayaVersiya(stranica, list), limit: limit(all, now) };
  });
}

/** Листы страницы, где есть что показать после перезагрузки: нерешённый запрос или версия не первая. */
export function svodkaStranicy(stranica: string, now = new Date()) {
  return poOcheredi(async () => {
    const poslednie = new Map<string, Zadanie>();
    for (const z of await vse(now)) if (z.stranica === stranica) poslednie.set(z.list, z);
    const listy = await Promise.all([...poslednie].map(async ([list, z]) => {
      const tekushaya = await tekushayaVersiya(stranica, list);
      return nereshen(z) || tekushaya !== 1 ? { list, id: z.id, status: z.status, reshenie: z.reshenie, tekushaya } : null;
    }));
    return listy.filter((x) => x !== null);
  });
}

export type Resheno = { ok: true; tekushaya: number } | { ok: false; error: "not_found" | "ne_gotovo" | "resheno" | "busy" };

/** «Оставить», «Отменить» (и отмена запроса из очереди), «Вернуть эту». Повтор того же решения — тот же ответ. */
export function reshit(b: DorabotkaReshenieIn, now = new Date()): Promise<Resheno> {
  return poOcheredi(async (): Promise<Resheno> => {
    if (b.delo === "vernut") {
      const lista = (await vse(now)).filter(togoZhe(b.stranica, b.list));
      if (!znakomayaStranica(b.stranica)) return { ok: false, error: "not_found" };
      if (lista.some(derzhit)) return { ok: false, error: "busy" };
      // вернуть можно только первую или ту, что человек уже оставлял
      if (b.versiya !== 1 && !lista.some((z) => z.reshenie === "ostavleno" && z.itog?.versiya === b.versiya)) return { ok: false, error: "not_found" };
      await postavitVersiyu(b.stranica, b.list, b.versiya);
      return { ok: true, tekushaya: b.versiya };
    }
    const prezhnee = await prochitat(b.id);
    if (!prezhnee) return { ok: false, error: "not_found" };
    const z = await srok(prezhnee, now);
    const gotovo = async (): Promise<Resheno> => ({ ok: true, tekushaya: await tekushayaVersiya(z.stranica, z.list) });
    const base = { ...z, updatedAt: now.toISOString() };
    if (b.delo === "ostavit") {
      if (z.reshenie === "ostavleno") return gotovo();
      if (z.reshenie || z.status === "cancelled") return { ok: false, error: "resheno" };
      if (z.status !== "done" || !z.itog) return { ok: false, error: "ne_gotovo" };
      // сперва версия: оборвись запись между двумя файлами, запрос останется нерешённым и «Оставить» повторится
      await postavitVersiyu(z.stranica, z.list, z.itog.versiya);
      await zapisat({ ...base, reshenie: "ostavleno", peredNovoj: !!b.pered_novoj });
    } else {
      if (z.reshenie === "otmeneno" || z.status === "cancelled") return gotovo();
      if (z.reshenie) return { ok: false, error: "resheno" };
      // из очереди — снять (аренды нет: поздний ответ воркера = lease_lost, версии нет); готовое и сбой — закрыть
      await zapisat(idyot(z) ? { ...base, status: "cancelled", lease: null, leaseUntil: null } : { ...base, reshenie: "otmeneno" });
    }
    return gotovo();
  });
}

/** Что видит страница по номеру задания. Тур версии (сотни килобайт) сюда не входит: страница берёт его отдельным запросом (`turTekushij`). */
export const vid = (z: Zadanie) => ({
  id: z.id, status: z.status, createdAt: z.createdAt, updatedAt: z.updatedAt, stranica: z.stranica, list: z.list, baza: z.baza,
  uroven: z.uroven, oblast: z.oblast, tekst: z.tekst, reshenie: z.reshenie, prichina: z.status === "failed" ? z.prichina : null,
  itog: z.itog && bezTura(z.itog),
});
const bezTura = <T extends { tur?: unknown }>(i: T): Omit<T, "tur"> => { const { tur, ...ostalnoe } = i; void tur; return ostalnoe; };

/**
 * Тур ПОКАЗАННОЙ версии листа в формате `t/d/<лист>.json` (страница сотни подставляет его вместо файла на сервере) — только чтение.
 * Версия 1, нет оставленной доработки с туром, чужая страница или негодное имя — null: страница берёт свой файл как была.
 */
export function turTekushij(stranica: string, list: string, now = new Date()): Promise<Record<string, unknown> | null> {
  return poOcheredi(async () => {
    if (!znakomayaStranica(stranica) || !dorabotkaSlug.safeParse(list).success) return null;
    const tek = await tekushayaVersiya(stranica, list);
    if (tek === 1) return null;
    const z = (await vse(now)).filter(togoZhe(stranica, list)).reverse().find((q) => q.reshenie === "ostavleno" && q.itog?.versiya === tek);
    return z?.itog?.tur ?? null;
  });
}

/**
 * Тур показанной версии и ручные правки комнат поверх него (страница накладывает их на данные тура). Ручная версия своего тура не хранит:
 * тур — от версии `tur_ot` (null — файл на странице, `tur: null`). Нечего подставлять (версия 1, чужая страница, нет ни тура, ни правок) — null.
 */
export function turIPravki(stranica: string, list: string, now = new Date()): Promise<{ versiya: number; tur: Record<string, unknown> | null; pravki: DorabotkaPravka[] } | null> {
  return poOcheredi(async () => {
    if (!znakomayaStranica(stranica) || !dorabotkaSlug.safeParse(list).success) return null;
    const tek = await tekushayaVersiya(stranica, list);
    if (tek === 1) return null;
    const lista = (await vse(now)).filter(togoZhe(stranica, list)).reverse();
    const ostavlena = (v: number) => lista.find((q) => q.reshenie === "ostavleno" && q.itog?.versiya === v)?.itog ?? null;
    const itog = ostavlena(tek);
    if (!itog) return null;
    const pravki = itog.pravki ?? [];
    const tur = itog.tur ?? (itog.tur_ot ? ostavlena(itog.tur_ot)?.tur ?? null : null);
    return { versiya: tek, tur: tur ?? null, pravki };      // versiya — с какой версией страница загружена: ручная правка идёт от неё (устарела — «устарело»)
  });
}

/** Взять самое старое ждущее задание (или с истёкшей арендой). Исчерпавшие попытки закрываются отказом. */
export function vzyat(now = new Date()): Promise<Zadanie | null> {
  return poOcheredi(async () => {
    for (const z of await vse(now)) {
      const broshennoe = z.status === "running" && (z.leaseUntil ?? 0) < now.getTime();
      if (z.status !== "queued" && !broshennoe) continue;
      const base = { ...z, updatedAt: now.toISOString() };
      if (z.attempts >= CFG.popytki) {
        await zapisat({ ...base, status: "failed", lease: null, leaseUntil: null, prichina: "попытки кончились: воркер не закончил в срок" });
        continue;
      }
      const taken: Zadanie = { ...base, status: "running", attempts: z.attempts + 1, lease: randomToken(), leaseUntil: now.getTime() + CFG.arenda_s * 1000 };
      await zapisat(taken);
      return taken;
    }
    return null;
  });
}

/** Ответ воркера. false — задания нет или аренда уже не та (отменено, просрочено, опоздавший ответ ничего не меняет). */
export function zakonchit(b: DorabotkaWorkerIn, now = new Date()): Promise<boolean> {
  return poOcheredi(async () => {
    const prezhnee = await prochitat(b.id);
    const z = prezhnee && (await srok(prezhnee, now));
    if (!z || z.status !== "running" || z.lease !== b.lease) return false;
    const base = { ...z, updatedAt: now.toISOString(), lease: null, leaseUntil: null };
    if (b.ishod === "gotovo") {
      const { versiya, plan, result, bylo, tur, vne, izmeneniya, zametki, sek } = b;
      await zapisat({ ...base, status: "done", prichina: null, itog: { versiya, plan, result, bylo, tur, vne, izmeneniya, zametki, sek } });
    } else if (b.ishod === "pozzhe") {
      await zapisat({ ...base, status: "queued", attempts: Math.max(0, z.attempts - 1), prichina: b.prichina });
    } else {
      await zapisat({ ...base, status: "failed", prichina: b.prichina });
    }
    return true;
  });
}
