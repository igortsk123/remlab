import { readFileSync } from "node:fs";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

// Z177-n49 д (решение владельца TG 367): PDF счёта подписки — вложением в письмо. Почтовик с необязательным 4-м аргументом
// (без вложений — ровно как было), имя файла, текст письма, предел 5 МБ. Транспорт nodemailer подменён — письма никуда не уходят.

const m = vi.hoisted(() => ({ sendMail: vi.fn(async () => ({ messageId: "x" })), createTransport: vi.fn() }));
vi.mock("nodemailer", () => ({ default: { createTransport: m.createTransport } }));

import { sendLeadEmail } from "@/lib/leads/mailer";
import { MAIL_PDF_MAX, invoiceFileName, invoiceMail } from "@/lib/subscription/mail";

const pdf = Buffer.from("%PDF-1.4 test");
const base = { id: 2, partnerName: "Этажи", invoiceNo: "17", invoiceDate: "2027-01-11", qty: 100, sumKop: 1990000, advanceKop: 0, purpose: "Оплата по счёту № 17" };

describe("Z177-n49 д: почтовик и вложение", () => {
  beforeEach(() => {
    m.sendMail.mockClear();
    m.createTransport.mockReset().mockImplementation(() => ({ sendMail: m.sendMail }));
  });
  afterEach(() => vi.unstubAllEnvs());

  it("без SMTP — false, транспорт не создаётся (как раньше)", async () => {
    vi.stubEnv("LEADS_SMTP_USER", "");
    vi.stubEnv("LEADS_SMTP_PASS", "");
    expect(await sendLeadEmail("a@x.test", "s", "t", [{ filename: "a.pdf", content: pdf, contentType: "application/pdf" }])).toBe(false);
    expect(m.createTransport).not.toHaveBeenCalled();
  });

  it("без вложений — письмо ровно как было: только from/to/subject/text", async () => {
    vi.stubEnv("LEADS_SMTP_USER", "box@x.test");
    vi.stubEnv("LEADS_SMTP_PASS", "p");
    expect(await sendLeadEmail("a@x.test", "Тема", "Текст")).toBe(true);
    expect(await sendLeadEmail("a@x.test", "Тема", "Текст", [])).toBe(true);
    for (const call of m.sendMail.mock.calls as unknown as [Record<string, unknown>][]) expect(call[0]).toEqual({ from: "remont-lab <box@x.test>", to: "a@x.test", subject: "Тема", text: "Текст" });
  });

  it("с вложением — передаётся транспорту как есть (имя, байты, application/pdf)", async () => {
    vi.stubEnv("LEADS_SMTP_USER", "box@x.test");
    vi.stubEnv("LEADS_SMTP_PASS", "p");
    const att = [{ filename: invoiceFileName("17", "2027-01-11"), content: pdf, contentType: "application/pdf" }];
    expect(await sendLeadEmail("a@x.test", "Тема", "Текст", att)).toBe(true);
    const arg = (m.sendMail.mock.calls[0] as unknown as [{ attachments: typeof att }])[0];
    expect(arg.attachments).toEqual(att);
    expect(arg.attachments[0]!.content.length).toBe(pdf.length);
  });

  it("ошибка транспорта — false, не падает", async () => {
    vi.stubEnv("LEADS_SMTP_USER", "box@x.test");
    vi.stubEnv("LEADS_SMTP_PASS", "p");
    m.sendMail.mockRejectedValueOnce(new Error("smtp down"));
    expect(await sendLeadEmail("a@x.test", "s", "t", [{ filename: "a.pdf", content: pdf, contentType: "application/pdf" }])).toBe(false);
  });

  it("имя файла «Счёт № N от ДД.ММ.ГГГГ.pdf»; «/» и прочие недопустимые знаки — дефисом", () => {
    expect(invoiceFileName("17", "2027-01-11")).toBe("Счёт № 17 от 11.01.2027.pdf");
    expect(invoiceFileName("17/2027", "2027-01-11")).toBe("Счёт № 17-2027 от 11.01.2027.pdf");
    expect(invoiceFileName('a\\b:c*?"<>|d', "2027-02-05")).toBe("Счёт № a-b-c-d от 05.02.2027.pdf");
  });

  it("текст письма: с вложением — «во вложении и в кабинете», без — «в кабинете»; предел 5 МБ", () => {
    expect(invoiceMail({ ...base, attached: true }).text).toContain("Счёт в PDF — во вложении и в кабинете: ");
    expect(invoiceMail({ ...base, attached: false }).text).toContain("Счёт в PDF — в кабинете: ");
    expect(invoiceMail(base).text).not.toContain("во вложении");
    expect(MAIL_PDF_MAX).toBe(5 * 1024 * 1024);
  });

  it("таймер кладёт invoice_pdf вложением application/pdf и проверяет предел", () => {
    const src = readFileSync("lib/subscription/repo.ts", "utf8");
    expect(src).toContain("i.invoice_pdf");
    expect(src).toMatch(/pdf\.length <= MAIL_PDF_MAX/);
    expect(src).toContain('contentType: "application/pdf"');
    expect(src).toMatch(/send\(d\.email, m\.subject, m\.text, att\)/);
  });
});
