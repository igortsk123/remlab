import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import PAKETY from "@/lib/partner-api/pakety.json";
import USLOVIYA from "@/lib/lk/usloviya.json";
import { paymentPurpose } from "@/lib/subscription/naznachenie";
import { RL_PREFIX, SUB_TERMS } from "@/lib/subscription/terms";

// Z134 п. 9 подписки: «сетка = договор». Договор — ЛИЦЕНЗИОННЫЙ (владелец 28.12, TG 7309, ❓457). Сроки, пороги и название позиции Приложения № 2
// и п. 4.4 — в генераторе договора (docs/dogovor-etazhi/sobrat_licenziya_v2.py); в коде они в одном месте (SUB_TERMS, lib/lk/usloviya.json
// и pakety.json). Тест сверяет текст договора с кодом: поменяли число в коде, а договор не тронули (или наоборот) — красный.
// Таблица цен в лицензионном генераторе переносится из файла владельца целиком (не текстом питона), поэтому цены сверяются
// с таблицей `PRICES` прежнего генератора (sobrat_dogovor.py): цены в обоих договорах одни.

const SRC = readFileSync(path.join(process.cwd(), "docs/dogovor-etazhi/sobrat_licenziya_v2.py"), "utf8");
const PRICE_SRC = readFileSync(path.join(process.cwd(), "docs/dogovor-etazhi/sobrat_dogovor.py"), "utf8");
/** Текст договора одной строкой: куски соседних строк питона ('…' '…') склеены, пробелы сжаты. */
const TEXT = SRC.replace(/'\s*\n\s*'/g, "").replace(/[\u00a0\u202f]/g, " ").replace(/\s+/g, " ");

/** Число прописью в скобках — так в договоре (одно слово на число; нового числа нет — тест просит добавить). */
const WORDS: Record<number, { nom: string; gen: string }> = {
  1: { nom: "один", gen: "одного" }, 2: { nom: "два", gen: "двух" }, 3: { nom: "три", gen: "трёх" }, 5: { nom: "пять", gen: "пяти" }, 10: { nom: "десять", gen: "десяти" },
};
const w = (n: number, key: "nom" | "gen"): string => {
  const x = WORDS[n];
  if (!x) throw new Error(`нет числа ${n} прописью — добавьте в WORDS и проверьте договор`);
  return x[key];
};

describe("договор ↔ код: сроки и пороги Приложения № 2", () => {
  it("подтверждение заявки — не позднее N рабочих дней", () => {
    expect(TEXT).toContain(`Не позднее ${SUB_TERMS.confirmBusinessDays} (${w(SUB_TERMS.confirmBusinessDays, "gen")}) рабочих дней с даты получения заявки`);
  });
  it("правка за N рабочих дней до счёта действует с него, позже — со следующего", () => {
    expect(TEXT).toContain(`не позднее чем за ${SUB_TERMS.changeBusinessDays} (${w(SUB_TERMS.changeBusinessDays, "nom")}) рабочих дней до ближайшего числа выставления`);
  });
  it("зачисление — не позднее N рабочего дня с поступления", () => {
    expect(TEXT).toContain(`не позднее ${SUB_TERMS.creditBusinessDays} (${w(SUB_TERMS.creditBusinessDays, "gen")}) рабочего дня с даты поступления`);
  });
  it("уведомления: окно темпа 30 дней, пороги 14 и 3 дня, не более 2 в месяц", () => {
    expect(TEXT).toContain(`при среднем расходе за последние ${SUB_TERMS.paceWindowDays} дней`);
    expect(TEXT).toContain(`менее чем на ${SUB_TERMS.lowDays} дней`);
    expect(TEXT).toContain(`менее чем на ${SUB_TERMS.criticalDays} дня`);
    expect(TEXT).toContain(`не более ${SUB_TERMS.mailsPerMonth} (${w(SUB_TERMS.mailsPerMonth, "gen")}) уведомлений в календарный месяц`);
  });
  it("счёт действителен для оплаты N рабочих дней с даты выставления (п. 4.4) — число из usloviya.json, одно с разовым счётом кабинета", () => {
    expect(SUB_TERMS.payBusinessDays).toBe(USLOVIYA.oplataRabDnej);
    expect(TEXT).toContain(`Счёт действителен для оплаты в течение ${USLOVIYA.oplataRabDnej} (${w(USLOVIYA.oplataRabDnej, "gen")}) рабочих дней с даты его выставления`);
  });
  it("число выставления — с 1-го по 28-е", () => {
    expect(TEXT).toContain(`(с ${SUB_TERMS.dayMin}-го по ${SUB_TERMS.dayMax}-е)`);
  });
});

describe("договор ↔ код: назначение платежа и сетка цен", () => {
  it("название позиции — «Лицензионное вознаграждение, Пакет N шт.» из usloviya.json, не «Распознавание планировок»", () => {
    expect(TEXT).toContain(`${USLOVIYA.usluga}, Пакет [N] шт. НДС не облагается`);
    expect(TEXT).not.toContain("Распознавание планировок, Пакет");
    expect(paymentPurpose({ invoiceNo: "1", invoiceDate: "2027-03-22", partnerId: "abc", qty: 5 })).toContain(`${USLOVIYA.usluga}, Пакет 5 шт.`);
  });

  it("шаблон назначения платежа в договоре — тот же, что строит код", () => {
    const m = /Назначение платежа: «([^»]+)»/.exec(TEXT);
    expect(m, "в договоре нет шаблона назначения платежа").not.toBeNull();
    const code = paymentPurpose({ invoiceNo: "111", invoiceDate: "2027-03-22", contractNo: "222", contractDate: "2027-01-10", partnerId: "abc", qty: 777 })
      .replace("№ 111", "№ [номер]").replace("22.03.2027", "[дд.мм.гггг]").replace("№ 222", "№ [номер]").replace("10.01.2027", "[дд.мм.гггг]").replace(`${RL_PREFIX}abc`, "[код]").replace("777", "[N]");
    expect(code).toBe(m![1]);
  });

  it("таблица цен договора — ступени и цены pakety.json (без лишних и пропавших)", () => {
    const body = /PRICES = \[([\s\S]*?)\]\n/.exec(PRICE_SRC)![1]!;
    const rows = [...body.matchAll(/\('([^']+)', '(\d+)'\)/g)].map((x) => ({ range: x[1]!.replace(/[\u00a0\u202f]/g, " "), rub: Number(x[2]) }));
    const tiers = [...PAKETY.ot].sort((a, b) => a.ot - b.ot);
    expect(rows.length).toBe(tiers.length);
    rows.forEach((r, i) => {
      const t = tiers[i]!, next = tiers[i + 1];
      const num = (n: number) => new Intl.NumberFormat("ru-RU").format(n).replace(/[\u00a0\u202f]/g, " ");
      expect(r.rub, `цена ступени от ${t.ot}`).toBe(t.rub);
      expect(r.range, `границы ступени от ${t.ot}`).toBe(next ? `${num(t.ot)}–${num(next.ot - 1)}` : `${num(t.ot)} и более`);
    });
  });

  it("код партнёра в договоре — «RL-…»: тот же префикс, что в коде", () => {
    expect(RL_PREFIX).toBe("RL-");
  });
});
