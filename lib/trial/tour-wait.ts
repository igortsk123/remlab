// Переход страницы /try в тур (`TrialResult`). Страница уходит, когда опубликована геометрия (`geometryReady`: `running` с версией данных или `done`),
// а тур задания ПАРТНЁРА открыт только у `done` (`open-id.ts:openTourId`, иначе 404 `not_found`): между ними бывает несколько миллисекунд
// (a6, Z177-n29: ~1 из 15 прогонов, Safari/Chromium — человек оставался на сыром JSON). Поэтому перед переходом спрашиваем тур (HEAD): 404 — ждём секунду и снова.

export const TOUR_WAIT_TRIES = 20;
export const TOUR_WAIT_STEP_MS = 1000;

/** Дождаться, пока тур не отвечает 404 (не дольше TOUR_WAIT_TRIES секунд), и перейти. `alive` — страница ещё нужна (эффект не снят). Сбой сети — идём сразу, как раньше. */
export async function goToTour(href: string, alive: () => boolean, go: (href: string) => void): Promise<void> {
  const url = href.split("#")[0]!;
  for (let i = 0; i < TOUR_WAIT_TRIES && alive(); i++) {
    try {
      const r = await fetch(url, { method: "HEAD", cache: "no-store", credentials: "same-origin" });
      if (r.status !== 404) break;
    } catch {
      break;
    }
    await new Promise((res) => setTimeout(res, TOUR_WAIT_STEP_MS));
  }
  if (alive()) go(href);
}
