// Z152-n2 (директор 28.12, ❓39): возврат подписан по-человечески — «не план» только когда это правда; `furniture` в ответе API — честно (true / false / null).
import { describe, expect, it } from "vitest";
import { describe as ledgerDescribe, refundWhy } from "@/lib/lk/ledger";
import { partnerFurniture, partnerPlanView } from "@/contracts/partner-api";

describe("Z152-n2: причина возврата в «Истории»", () => {
  it("тур без мебели — свои слова, не «не план»", () => {
    const w = refundWhy("done", "no_furniture");
    expect(w.title).toBe("тур без мебели — возврат");
    expect(w.title).not.toContain("не план");
    expect(w.sub).toContain("мебель в нём не получилась");
  });

  it("не план — только по коду not_plan / no_plan; срок, отмена и наш сбой — отдельно", () => {
    expect(refundWhy("failed", "not_plan").title).toBe("не план — возврат");
    expect(refundWhy("failed", "no_plan").title).toBe("не план — возврат");
    expect(refundWhy("expired", null).title).toBe("срок задания вышел — возврат");
    expect(refundWhy("cancelled", null).title).toBe("задание отменено — возврат");
    for (const code of ["vlm_error", "stale", "internal", null]) expect(refundWhy("failed", code).title, String(code)).toBe("не получилось — возврат");
    expect(refundWhy(null, null).title).not.toContain("не план");                                   // строка без задания — тоже не «не план»
  });

  it("строка журнала несёт причину: заголовок и пояснение", () => {
    const d = ledgerDescribe({
      id: "1", kind: "refund", qty: 1, note: null, job_id: "0123456789abcdef", at: "2026-12-28T10:00:00Z", balance: 5, total: 1,
      partner_ref: "flat-1", partner_label: null, job_status: "done", job_error: "no_furniture", invoice_no: null, sum_rub: null, pay_no: null, paid_on: null,
    });
    expect(d.label).toBe("Возврат");
    expect(d.title).toContain("тур без мебели — возврат");
    expect(d.sub).not.toBe("");
  });
});

describe("Z152-n2: furniture в ответе API", () => {
  it("true / false только у готового и только по отметке воркера; иначе null", () => {
    expect(partnerFurniture("ready", "furniture")).toBe(true);
    expect(partnerFurniture("ready", "no_furniture")).toBe(false);
    expect(partnerFurniture("ready", null)).toBeNull();                                              // воркер без отметки — не угадываем
    for (const s of ["queued", "running", "failed", "expired"] as const) expect(partnerFurniture(s, "furniture"), s).toBeNull();
  });

  it("поле в закрытом виде ответа есть и обязательно (лишних полей по-прежнему нет)", () => {
    const base = { id: "i", externalRef: "r", status: "ready", error: null, createdAt: "a", startedAt: "s", finishedAt: "b", expiresAt: "c", tourUrl: "u" };
    expect(partnerPlanView.safeParse({ ...base, furniture: false }).success).toBe(true);
    expect(partnerPlanView.safeParse({ ...base, furniture: null }).success).toBe(true);
    expect(partnerPlanView.safeParse(base).success).toBe(false);
    expect(partnerPlanView.safeParse({ ...base, furniture: true, lisheje: 1 }).success).toBe(false);
  });
});
