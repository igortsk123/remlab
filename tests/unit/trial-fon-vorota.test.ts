// Z30 Ф1 (фоновая сборка 3D, план советника plan-fon-try-07): версия с мебелью, которую воркер публикует СРАЗУ после «стен», не открывает ссылку клиенту.
// Ворота смотрят ровно одну точку правды — строку подтверждения пересборки (`trial_rebuilds`, kind 'edit', progress.confirm = true). Фоновая версия идёт
// через `/api/trial/worker/bundle` задания и пересборки не создаёт, поэтому подтверждением быть не может; тест держит это условие от случайной правки.
import { readFileSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

import { CONFIRMED_SQL, gateCheck, type TourCreds } from "@/lib/trial/buyer-gate";
import { editKeyHash } from "@/lib/trial/edit-key";

const NONE: TourCreds = { urlKey: null, cookieKey: null, worker: false };
const HASH = editKeyHash("AgentKey_0123456789-ab");

describe("фон /try: ворота клиента", () => {
  it("подтверждение — только строка пересборки edit с progress.confirm; версия данных и метка фона в условие не входят", () => {
    const text = CONFIRMED_SQL.queryChunks.map((c) => (typeof c === "object" && c && "value" in c ? (c as { value: string[] }).value.join("") : "")).join(" ");
    expect(text).toContain("trial_rebuilds");
    expect(text).toContain("r.kind = 'edit'");
    expect(text).toContain(`progress @> '{"confirm": true}'`);
    expect(text).not.toMatch(/bundle|version|fon/i);
  });

  it("задание с ключом, версия с мебелью уже есть, подтверждения нет — покупателю закрыто (и страница, и данные)", async () => {
    const jobWithFonVersion = { keyHash: HASH, confirmed: false };    // `confirmed` считает только CONFIRMED_SQL — фон его не меняет
    for (const page of [true, false]) {
      expect(await gateCheck({ access: async () => jobWithFonVersion, creds: NONE }, "FonJob0000000000000000", page)).toEqual({ open: false, pass: null });
    }
  });

  it("ворота не знают про версии: файл buyer-gate.ts не читает bundle_version и не упоминает фон", () => {
    const src = readFileSync(join(__dirname, "../../lib/trial/buyer-gate.ts"), "utf8");
    expect(src).not.toMatch(/bundle_version|bundleVersion|\bfon\b/);
  });
});
