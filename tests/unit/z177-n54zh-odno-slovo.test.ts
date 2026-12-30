import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";

// Z177-n54ж (находка d1 №7): одно и то же действие — «Оплата пришла» — в строке «Счетов» и на странице партнёра;
// «Оплачен» на кнопке читалось как статус счёта.
const LK = path.join(process.cwd(), "components/lk");
const read = (f: string) => readFileSync(path.join(LK, f), "utf8");

describe("Z177-n54ж: одно слово для действия «оплата пришла»", () => {
  it("кнопка в строке счёта называется «Оплата пришла», а не «Оплачен»", () => {
    const src = read("SchetaView.tsx");
    expect(src).toContain(">Оплата пришла</Button>");
    expect(src).not.toMatch(/>Оплачен<\/Button>/);
  });
  it("подсказка под списком счетов называет ту же кнопку (приёмка c5g 30.12: там оставалось «Оплачен»)", () => {
    const src = read("SchetaView.tsx");
    expect(src).toContain("«Оплата пришла» — планировки сразу в пакет партнёра");
    expect(src).not.toContain("«Оплачен» — планировки");
  });
  it("подсказка после выставления счёта называет ту же кнопку", () => {
    expect(read("IssueInvoiceDialog.tsx")).toContain("нажмите «Оплата пришла»");
  });
  it("на странице партнёра то же слово", () => {
    expect(read("NachisleniyaView.tsx")).toContain(">Оплата пришла</Button>");
  });
});
