import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { ruDateLong } from "@/lib/subscription/calendar";
import { confirmationMail } from "@/lib/subscription/mail";
import { accessNote } from "@/lib/admin/nachisleniya";

// Z177-n49, добавка (итоги a6 n51 и находка n47): дата договора словами, письмо подтверждения с заглавной, «Письмо не отправлено» у счёта подписки,
// ближайший счёт в карточке подписки — та же nextInvoice, причина остановки/возврата в карточке партнёра.

const src = (p: string) => readFileSync(path.join(process.cwd(), p), "utf8");
const MAIL = { id: 2, partnerName: "ООО «Этажи»", partnerId: "etazhi", qty: 100, unit: 199, sum: 19900, day: 5, firstInvoice: "2027-01-11" };

describe("Z177-n49 добавка: дата договора словами", () => {
  it("1 декабря 2026, 28 декабря 2026, 12 января 2027 — без «г.» и без ГГГГ-ММ-ДД", () => {
    expect(ruDateLong("2026-12-01")).toBe("1 декабря 2026");
    expect(ruDateLong("2026-12-28")).toBe("28 декабря 2026");
    expect(ruDateLong("2027-01-12")).toBe("12 января 2027");
  });
  it("«Админ → Подписки» показывает договор через ruDateLong (не сырую дату)", () => {
    expect(src("lib/subscription/admin.ts")).toMatch(/` от \$\{ruDateLong\(r\.cd\)\}`/);
  });
});

describe("Z177-n49 добавка: письмо подтверждения", () => {
  it("первая строка после приветствия — «Подписка П-0002 подтверждена» с заглавной и номером как есть", () => {
    const t = confirmationMail(MAIL).text.split("\n").filter(Boolean);
    expect(t[0]).toBe("Здравствуйте!");
    expect(t[1]).toBe("Подписка П-0002 подтверждена — «ООО «Этажи»».");
    expect(confirmationMail(MAIL).text).not.toMatch(/подписка п-/);
  });
  it("изменение и отмена — тоже с заглавной", () => {
    expect(confirmationMail({ ...MAIL, changeFrom: "2027-02-08" }).text.split("\n")[2]).toBe("Подписка П-0002: изменение принято — «ООО «Этажи»».");
    expect(confirmationMail({ ...MAIL, cancel: true, changeFrom: "2027-02-08" }).text.split("\n")[2]).toBe("Подписка П-0002 отменена — «ООО «Этажи»».");
  });
});

describe("Z177-n49 добавка: причина остановки/возврата (карточка партнёра)", () => {
  const stop = { action: "partner.stop", d: "29.12", reason: "долг по счёту" };
  const resume = { action: "partner.resume", d: "30.12", reason: null };
  it("остановлен — «Остановлен 29.12: причина …»", () => {
    expect(accessNote(true, "долг по счёту", [stop])).toBe("Остановлен 29.12: причина долг по счёту");
    expect(accessNote(true, "старая остановка без журнала", [])).toBe("Остановлен: причина старая остановка без журнала");
  });
  it("возвращён — когда и за что останавливали; не останавливали — строки нет", () => {
    expect(accessNote(false, null, [resume, stop])).toBe("Возвращён 30.12 (был остановлен 29.12: причина долг по счёту)");
    expect(accessNote(false, null, [resume])).toBe("Возвращён 30.12");
    expect(accessNote(false, null, [])).toBeNull();
  });
  it("показ — в «Начисления» партнёра одной строкой", () => {
    expect(src("components/lk/NachisleniyaView.tsx")).toMatch(/data-testid="prichina-ostanovki">\{s\.accessNote\}/);
  });
});

describe("Z177-n49 добавка: карточка подписки", () => {
  const admin = src("lib/subscription/admin.ts");
  const view = src("components/lk/PodpiskiAdmin.tsx");
  it("ближайший счёт — та же nextInvoice/invoiceDate, своей проверки выходных нет", () => {
    expect(admin).toMatch(/import \{ nextInvoice, paramsFor, type Change \} from "@\/lib\/subscription\/repo"/);
    expect(admin).not.toMatch(/getUTCDay|isBusinessDay|kalendar\.json/);
    expect(view).toMatch(/data-testid="blizhajshij-schet">Ближайший счёт \{ruDate\(s\.nextInvoice\)\}/);
  });
  it("счёт подписки без письма — «Письмо не отправлено» по mailed_at", () => {
    expect(admin).toMatch(/\(mailed_at is not null\) as mailed/);
    expect(view).toMatch(/\{!i\.mailed && <span[^>]*data-testid="pismo-ne-otpravleno"> · Письмо не отправлено<\/span>\}/);
  });
});
