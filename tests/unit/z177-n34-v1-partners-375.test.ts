// Z177 n34-в1 (d1): на «Партнёрах» на 375 у партнёра с длинным названием метка «Активен» вылезала за край карточки.
// Название сжимается и переносится (min-w-0 + overflow-wrap), метка не сжимается и остаётся в карточке.
import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";

describe("«Партнёры», карточка на телефоне", () => {
  const v = readFileSync(path.join(process.cwd(), "components/lk/PartnersView.tsx"), "utf8");
  it("название — min-w-0 и перенос по знакам; метка статуса — shrink-0 рядом", () => {
    expect(v).toMatch(/className="min-w-0 text-md font-semibold text-primary \[overflow-wrap:anywhere\]" data-testid="partner-card-name"/);
    expect(v).toContain('<span className="shrink-0" data-testid="partner-card-status"><StatusBadge status={p.status} /></span>');
  });
  it("название и метка — в одной строке flex с gap (метка правее названия)", () => {
    const i = v.indexOf('data-testid="partner-card-name"');
    expect(v.slice(i - 220, i)).toContain("flex items-center justify-between gap-3");
    expect(v.indexOf('data-testid="partner-card-status"')).toBeGreaterThan(i);
  });
});
