// Очередь «Доработать» на этажах (план etazhi-dorabotka-01, T-20261208-23). Листы этажей — папки пачки на DEV, а не задания /try,
// поэтому очередь лёгкая, файлами: по json на задание в томе пробы (`<TRIAL_DIR>/etazhi-dorabotka/`; чистка пробы эту папку не трогает).
// Воркер DEV забирает задание сам (`/api/etazhi/dorabotka/worker`, тот же Bearer, что у воркера /try).
// Приложение одно, поэтому «взять задание» и «посчитать потолок» защищены очередью промисов в процессе.
// Выключатель: ETAZHI_DORABOTKA=1; без него ручки отвечают 404.

import { promises as fs } from "node:fs";
import path from "node:path";
import type { DorabotkaIn, DorabotkaWorkerIn } from "@/contracts/etazhi-dorabotka";
import CFG from "@/lib/etazhi/dorabotka.json";
import { randomToken, TOKEN_RE } from "@/lib/token";
import { trialDir } from "@/lib/trial/config";

export const dorabotkaOn = (env: Record<string, string | undefined> = process.env): boolean => env.ETAZHI_DORABOTKA === "1";

export type DorabotkaStatus = "queued" | "running" | "done" | "failed";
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
  itog: Omit<Extract<DorabotkaWorkerIn, { ishod: "gotovo" }>, "ishod" | "id" | "lease"> | null;
};

const dir = (env = process.env) => path.join(trialDir(env), "etazhi-dorabotka");

let hvost: Promise<unknown> = Promise.resolve();
function poOcheredi<T>(fn: () => Promise<T>): Promise<T> {
  const r = hvost.then(fn, fn);
  hvost = r.catch(() => undefined);
  return r;
}

async function zapisat(z: Zadanie): Promise<void> {
  await fs.mkdir(dir(), { recursive: true });
  const put = path.join(dir(), `${z.id}.json`);
  await fs.writeFile(`${put}.part`, JSON.stringify(z), "utf8");
  await fs.rename(`${put}.part`, put);
}

export async function zadanie(id: string): Promise<Zadanie | null> {
  if (!TOKEN_RE.test(id)) return null;
  try {
    return JSON.parse(await fs.readFile(path.join(dir(), `${id}.json`), "utf8")) as Zadanie;
  } catch {
    return null;
  }
}

/** Все задания, старые первыми. Битый файл пропускается. */
async function vse(): Promise<Zadanie[]> {
  const names = await fs.readdir(dir()).catch(() => [] as string[]);
  const out: Zadanie[] = [];
  for (const n of names) {
    if (!n.endsWith(".json")) continue;
    const z = await zadanie(n.slice(0, -5));
    if (z) out.push(z);
  }
  return out.sort((a, b) => a.createdAt.localeCompare(b.createdAt) || a.id.localeCompare(b.id));
}

export type Postavleno =
  | { ok: true; id: string; povtor: boolean }
  | { ok: false; error: "unknown_page" | "busy" | "limit_hour" | "limit_day" };

export function postavit(inp: DorabotkaIn, now = new Date()): Promise<Postavleno> {
  return poOcheredi(async () => {
    if (!Object.prototype.hasOwnProperty.call(CFG.stranicy, inp.stranica)) return { ok: false, error: "unknown_page" };
    const all = await vse();
    const { request_id, ...rest } = inp;
    const same = all.find((z) => z.requestId === request_id && z.stranica === inp.stranica && z.list === inp.list);
    if (same) return { ok: true, id: same.id, povtor: true };
    if (all.some((z) => z.stranica === inp.stranica && z.list === inp.list && (z.status === "queued" || z.status === "running")))
      return { ok: false, error: "busy" };
    const za = (ms: number) => all.filter((z) => now.getTime() - Date.parse(z.createdAt) < ms).length;
    if (za(3_600_000) >= CFG.chas_max) return { ok: false, error: "limit_hour" };
    if (za(86_400_000) >= CFG.sutki_max) return { ok: false, error: "limit_day" };
    const at = now.toISOString();
    const id = randomToken();
    await zapisat({ ...rest, id, requestId: request_id, status: "queued", createdAt: at, updatedAt: at, attempts: 0,
      lease: null, leaseUntil: null, prichina: null, itog: null });
    return { ok: true, id, povtor: false };
  });
}

/** История доработок листа для страницы — без плана и аренды. */
export async function istoriya(stranica: string, list: string) {
  return (await vse()).filter((z) => z.stranica === stranica && z.list === list).map((z) => ({
    id: z.id, status: z.status, createdAt: z.createdAt, tekst: z.tekst, oblast: z.oblast, baza: z.baza,
    versiya: z.itog?.versiya ?? null, vne: z.itog?.vne.n ?? null,
  }));
}

/** Что видит страница по номеру задания. */
export const vid = (z: Zadanie) => ({
  id: z.id, status: z.status, createdAt: z.createdAt, updatedAt: z.updatedAt, stranica: z.stranica, list: z.list, baza: z.baza,
  uroven: z.uroven, oblast: z.oblast, tekst: z.tekst, prichina: z.status === "failed" ? z.prichina : null, itog: z.itog,
});

/** Взять самое старое ждущее задание (или с истёкшей арендой). Исчерпавшие попытки закрываются отказом. */
export function vzyat(now = new Date()): Promise<Zadanie | null> {
  return poOcheredi(async () => {
    for (const z of await vse()) {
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

/** Ответ воркера. false — задания нет или аренда уже не та (опоздавший ответ ничего не меняет). */
export function zakonchit(b: DorabotkaWorkerIn, now = new Date()): Promise<boolean> {
  return poOcheredi(async () => {
    const z = await zadanie(b.id);
    if (!z || z.status !== "running" || z.lease !== b.lease) return false;
    const base = { ...z, updatedAt: now.toISOString(), lease: null, leaseUntil: null };
    if (b.ishod === "gotovo") {
      const { versiya, plan, result, vne, zametki, sek } = b;
      await zapisat({ ...base, status: "done", prichina: null, itog: { versiya, plan, result, vne, zametki, sek } });
    } else if (b.ishod === "pozzhe") {
      await zapisat({ ...base, status: "queued", attempts: Math.max(0, z.attempts - 1), prichina: b.prichina });
    } else {
      await zapisat({ ...base, status: "failed", prichina: b.prichina });
    }
    return true;
  });
}
