// Не больше двух загрузок одного партнёра разом (совет v4 § 9 «Файл»; П5 — российский вход: файл до 15 МБ по медленной дороге идёт минутами
// и держит соединение). Счёт — в памяти процесса: приложение на проде одно (`docker-compose.yml`, служба `app`); при нескольких процессах
// предел станет «по два на процесс» — тогда переносить в базу. Третья загрузка — сразу 429 `too_many_uploads` с `Retry-After`, файл не читаем.

export const MAX_UPLOADS = 2;
export const UPLOAD_RETRY_SEC = 15;

const g = globalThis as unknown as { __remlabPartnerUploads?: Map<string, number> };
const busy = (): Map<string, number> => (g.__remlabPartnerUploads ??= new Map());

/** Занять место загрузки партнёра: функция «освободить» (вызывать один раз, в finally) или `null` — мест нет. */
export function takeUploadSlot(partnerId: string, max = MAX_UPLOADS): (() => void) | null {
  const m = busy();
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
