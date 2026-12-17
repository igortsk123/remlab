// Тесты /try на настоящей Postgres делят одну БД, а vitest гоняет файлы параллельно; часть файлов начинает с `delete from trial_jobs`
// (trial-claim, trial-nekorrektna-db, trial-stena-razrez-db) — чужие задания и очередь пропадают посреди теста (FK, undefined, 404, 429).
// Каждый такой файл на время всех своих тестов берёт этот замок (сеансовый, на отдельном соединении): файлы идут по одному.
export const TRIAL_DB_LOCK_KEY = 2026111001;
export const TRIAL_DB_LOCK_WAIT_MS = 600_000;

export type TrialDbLock = { release: () => Promise<void> };

export async function lockTrialDb(url: string): Promise<TrialDbLock> {
  const postgres = (await import("postgres")).default;
  const lock = postgres(url, { max: 1, onnotice: () => undefined });
  await lock`select pg_advisory_lock(${TRIAL_DB_LOCK_KEY})`;
  return {
    release: async () => {
      try {
        await lock`select pg_advisory_unlock(${TRIAL_DB_LOCK_KEY})`;
      } finally {
        await lock.end();
      }
    },
  };
}
