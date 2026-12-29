// Z177 (n29 a6 · n30б d1): страница /try уходит в тур при опубликованной геометрии (`running`), а тур задания партнёра открыт только у `done` — окно в миллисекунды,
// ~1 из 15 прогонов человек оставался на сыром JSON `not_found`. Теперь перед переходом спрашиваем тур (HEAD) и ждём, пока он не перестанет отвечать 404.
// Полоса разделов на телефоне ставит текущий раздел в видимую часть; фильтры «Заданий» встают в строку только от 1280 px.
import { readFileSync } from "node:fs";
import path from "node:path";
import { afterEach, describe, expect, it, vi } from "vitest";
import { TOUR_WAIT_STEP_MS, TOUR_WAIT_TRIES, goToTour } from "@/lib/trial/tour-wait";

const src = (p: string) => readFileSync(path.join(process.cwd(), p), "utf8");

describe("goToTour: ждём, пока тур не перестанет отвечать 404", () => {
  afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); });
  const run = async (statuses: Array<number | "net">, alive = () => true) => {
    vi.useFakeTimers();
    const calls: string[] = [];
    vi.stubGlobal("fetch", vi.fn(async (u: string, o: RequestInit) => {
      calls.push(`${o.method} ${u}`);
      const s = statuses[Math.min(calls.length - 1, statuses.length - 1)]!;
      if (s === "net") throw new Error("net");
      return { status: s } as Response;
    }));
    const go = vi.fn();
    const p = goToTour("/try/abc/tour?lang=ru&k=K#plan", alive, go);
    await vi.advanceTimersByTimeAsync(TOUR_WAIT_TRIES * TOUR_WAIT_STEP_MS + 100);
    await p;
    return { calls, go };
  };
  it("тур сразу открыт — один запрос HEAD без якоря, переход на полный адрес", async () => {
    const { calls, go } = await run([200]);
    expect(calls).toEqual(["HEAD /try/abc/tour?lang=ru&k=K"]);
    expect(go).toHaveBeenCalledWith("/try/abc/tour?lang=ru&k=K#plan");
  });
  it("404, 404, потом 200 — три запроса, один переход (гонка done закрыта)", async () => {
    const { calls, go } = await run([404, 404, 200]);
    expect(calls.length).toBe(3);
    expect(go).toHaveBeenCalledTimes(1);
  });
  it("всё время 404 — не дольше 20 попыток, потом всё равно переходим (как раньше)", async () => {
    const { calls, go } = await run([404]);
    expect(calls.length).toBe(TOUR_WAIT_TRIES);
    expect(go).toHaveBeenCalledTimes(1);
  });
  it("сбой сети — идём сразу; страница уже не нужна — не переходим", async () => {
    expect((await run(["net"])).go).toHaveBeenCalledTimes(1);
    expect((await run([404], () => false)).go).not.toHaveBeenCalled();
  });
});

describe("страницы: переход, полоса разделов, фильтры", () => {
  it("TrialResult уходит в тур через goToTour (не прямым replace)", () => {
    const r = src("components/trial/TrialResult.tsx");
    expect(r).toContain("goToTour(href, () => alive");
    expect(r).not.toMatch(/setTimeout\(\(\) => window\.location\.replace\(href\)/);
    expect(r).toContain("waitSum ? OPEN_TOUR_DELAY_MS : 0");
  });
  it("Shell: полоса разделов ставит текущий раздел в видимую часть", () => {
    const s = src("components/lk/Shell.tsx");
    expect(s).toContain("ref={strip}");
    expect(s).toContain('[aria-current="page"]');
    expect(s).toContain("nav.scrollLeft");
  });
  it("«Задания»: фильтры и поиск в одну строку только от 1280 px (на 768 страница была шире окна)", () => {
    const v = src("components/lk/PlansView.tsx");
    expect(v).toContain("min-[1280px]:flex-row min-[1280px]:items-center");
    expect(v).not.toContain("md:flex-row md:items-center md:justify-between\">\n          {chips}");
  });
});
