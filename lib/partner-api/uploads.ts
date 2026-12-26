import { PREDELY_DEFAULT } from "@/lib/partner-api/predely";

// Не больше N загрузок одного партнёра разом (N — предел партнёра «одновременных запросов»: по умолчанию 40, свой задаёт админ, `predely.ts`; совет v4 § 9 «Файл»; П5 — российский вход: файл до 15 МБ по медленной дороге идёт минутами
// и держит соединение). Счёт — в памяти процесса: приложение на проде одно (`docker-compose.yml`, служба `app`); при нескольких процессах
// предел станет «по N на процесс» — тогда переносить в базу. Лишняя загрузка — сразу 429 `too_many_uploads` с `Retry-After`, файл не читаем.

export const MAX_UPLOADS: number = PREDELY_DEFAULT.concurrent;   // умолчание, когда предел партнёра не передан
export const UPLOAD_RETRY_SEC = 15;

// Пробы связи (`GET|POST /proba`, 1 и 15 МБ, медленная дорога держит их минутами) — тоже не больше двух разом, своим счётом:
// проба не занимает место загрузки и наоборот (приёмка a1 У2: 30 одновременных проб по 15 МБ роняли приложение при mem_limit 1g).
export const MAX_PROBAS = 2;

const g = globalThis as unknown as { __remlabPartnerUploads?: Map<string, number>; __remlabPartnerProbas?: Map<string, number> };
const busy = (): Map<string, number> => (g.__remlabPartnerUploads ??= new Map());
const busyProba = (): Map<string, number> => (g.__remlabPartnerProbas ??= new Map());

/** Занять место загрузки партнёра: функция «освободить» (вызывать один раз, в finally) или `null` — мест нет. */
export const takeUploadSlot = (partnerId: string, max = MAX_UPLOADS): (() => void) | null => takeSlot(busy(), partnerId, max);
/** Занять место пробы партнёра — так же; освобождать, когда тело пробы ушло целиком или оборвалось. */
export const takeProbaSlot = (partnerId: string, max = MAX_PROBAS): (() => void) | null => takeSlot(busyProba(), partnerId, max);

function takeSlot(m: Map<string, number>, partnerId: string, max: number): (() => void) | null {
  const n = m.get(partnerId) ?? 0;
  if (n >= max) return null;
  m.set(partnerId, n + 1);
  let done = false;
  return () => {
    if (done) return;
    done = true;
    const left = (m.get(partnerId) ?? 1) - 1;
    if (left > 0) m.set(partnerId, left);
    else m.delete(partnerId);
  };
}

/** Сколько загрузок партнёра идёт сейчас (для тестов и журнала). */
export const uploadsInFlight = (partnerId: string): number => busy().get(partnerId) ?? 0;
/** Сколько проб партнёра идёт сейчас. */
export const probasInFlight = (partnerId: string): number => busyProba().get(partnerId) ?? 0;
