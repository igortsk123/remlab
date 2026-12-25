// Z120 (план устойчивости /try, слабое место 3): сбой 3D не мешает планировке — страница отказа показывает «Посмотреть планировку»,
// когда план уже на сервере, и пишет честно, что не вышло именно 3D.
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { trialErrorCode, trialJobViewS1, type TrialStage } from "@/contracts/trial";
import { textOf } from "@/lib/trial/i18n";
import { PLANWALK_PAGE, viewerKeyHref } from "@/lib/trial/owner-check";
import { planBuilt } from "@/lib/trial/steps";

const KEY = "k".repeat(22);

describe("planBuilt: план показываем, только если планировка уже построена", () => {
  it("упало до готовой планировки (чтение листа) — нет", () => {
    for (const stage of ["queued", "raster", "labels"] as const) {
      for (const code of ["pipeline_error", "lease_lost", "timeout"] as const) expect(planBuilt(code, stage)).toBe(false);
    }
  });

  it("упало после планировки (сверка, сборка 3D) по общему коду или по сроку — да", () => {
    for (const stage of ["walls", "repair", "verify", "redraw", "export"] as const) {
      for (const code of ["pipeline_error", "lease_lost", "timeout"] as const) expect(planBuilt(code, stage)).toBe(true);
    }
  });

  it("код со своим текстом (не план, лимит…) и пустое — нет: у них свой разговор с человеком", () => {
    const own = trialErrorCode.options.filter((c) => !["pipeline_error", "lease_lost", "timeout"].includes(c));
    expect(own.length).toBeGreaterThan(3);
    for (const code of own) expect(planBuilt(code, "export")).toBe(false);
    expect(planBuilt(null, "export")).toBe(false);
    expect(planBuilt("pipeline_error", null)).toBe(false);
    expect(planBuilt("pipeline_error", undefined)).toBe(false);
  });

  it("все шаги конвейера покрыты (новый шаг не проскочит молча: либо до планировки, либо после)", () => {
    const after = trialStageOptions().filter((s) => planBuilt("pipeline_error", s));
    expect(after.sort()).toEqual(["done", "export", "redraw", "repair", "verify", "walls"]);
  });
});

function trialStageOptions(): TrialStage[] {
  return ["queued", "raster", "labels", "walls", "repair", "verify", "redraw", "export", "done"];
}

describe("viewerKeyHref: просмотрщик плана по ключу правки загрузившего", () => {
  it("адрес плана — с ключом и языком, внутри адреса просмотрщика закодирован целиком", () => {
    const h = viewerKeyHref("https://x.test", "AbC_d-1", KEY, "en");
    expect(h.startsWith(`${PLANWALK_PAGE}?plan=`)).toBe(true);
    expect(decodeURIComponent(h.split("?plan=")[1]!)).toBe(`https://x.test/api/trial/AbC_d-1/plan?k=${KEY}&lang=en`);
    expect(viewerKeyHref("https://x.test", "i", KEY)).toContain(encodeURIComponent("&lang=ru"));
  });
});

describe("вид задания: поле planReady", () => {
  const base = {
    id: "x".repeat(22), status: "failed", stage: "export", stages: [], createdAt: "2026-12-25T10:00:00.000Z", finishedAt: null, elapsedSec: 5,
    queueAhead: null, workerAlive: true, errorCode: "pipeline_error", resultVersion: 0, bundleVersion: 0, rebuild: null, rebuildError: null,
    reader: "etazhi", queueBusy: false, queueFreeAt: null, askSizes: false, ask: null,
  };
  it("старый ответ без поля читается как false (страница не ломается на задании от прежней сборки)", () => {
    expect(trialJobViewS1.parse(base).planReady).toBe(false);
  });
  it("true доходит до страницы", () => {
    expect(trialJobViewS1.parse({ ...base, planReady: true }).planReady).toBe(true);
  });
});

describe("страница отказа и тексты", () => {
  const page = readFileSync("components/trial/TrialStatus.tsx", "utf8");
  const pub = readFileSync("lib/trial/repo-public.ts", "utf8");

  it("кнопка идёт от planReady И planBuilt; ссылка — владельцу по ?o=, загрузившему по ключу правки; ключ — 22 знака", () => {
    expect(page).toMatch(/job\.status === "failed" && job\.planReady && planBuilt\(job\.errorCode, job\.stage\)/);
    expect(page).toMatch(/okOwnerKey\(owner\) \? viewer3dHref\(origin, id, owner as string, lang\) : \/\^\[A-Za-z0-9_-\]\{22\}\$\/\.test\(kk \?\? ""\) \? viewerKeyHref\(origin, id, kk as string, lang\)/);
    expect(page).toContain('data-testid="trial-plan-kept"');
  });

  it("сервер считает поле только у failed", () => {
    expect(pub).toMatch(/planReady: r\.status === "failed" && await hasPlan\(r\.id\)/);
  });

  it("тексты RU и EN есть; про 3D честно, про сверку — прежний текст", () => {
    expect(textOf("ru").msg.planLink).toBe("Посмотреть планировку");
    expect(textOf("en").msg.planLink).toBe("View the floor plan");
    expect(textOf("ru").msg.planReadyText).toMatch(/3D.*не получилось/);
    expect(textOf("en").msg.planReadyText).toMatch(/couldn't build the 3D/);
    expect(page).toMatch(/failPart\(job\.errorCode, job\.stage\) !== "check" \? t\.msg\.planReadyText/);   // у «сверка не дошла» остаётся свой честный текст
  });
});
