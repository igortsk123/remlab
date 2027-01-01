import * as React from "react";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

vi.stubGlobal("React", React);   // vitest собирает .tsx классическим JSX — React нужен глобально

import { DogovorPanel } from "@/components/lk/PartnerPanels";
import type { FajlItem } from "@/lib/partner/dogovor-repo";
import { PARTNER_DOGOVOR_MAKET, PARTNER_DOGOVOR_VHOD, PARTNER_DOGOVOR_VID, partnerDogovorView, type DogovorVhod } from "./fixtures/lk/m2/partner-dogovor";

// Z3944 (план Астры № 319, M2 partner-dogovor): данные состояния «Партнёр · договор» собираются из известных входных, вид предсказуем.
// Ожидаемый вид записан отдельно литералом (PARTNER_DOGOVOR_VID — то, что рисует экран; PARTNER_DOGOVOR_MAKET — что нарисовано в макете); настоящий экран `DogovorPanel` проверяется отрисовкой.

const clone = <T,>(x: T): T => structuredClone(x);
const noop = () => undefined;
const text = (html: string) => html.replace(/<[^>]*>/g, " ").replace(/\s+/g, " ");
const fajl = (id: number, p: Partial<FajlItem> = {}): FajlItem => ({ ...clone(PARTNER_DOGOVOR_VHOD.faily![0]!), id, ...p });
const render = (v: DogovorVhod) => renderToStaticMarkup(createElement(DogovorPanel, { partnerId: v.partnerId, tekushchee: v.tekushchee, faily: v.faily, fallback: v.fallback, onEdit: noop }));

describe("partner-dogovor: вход → вид", () => {
  it("вид входа = ответ экрана, строка в строку", () => {
    expect(partnerDogovorView(PARTNER_DOGOVOR_VHOD)).toEqual(PARTNER_DOGOVOR_VID);
  });

  it("чистая: тот же вход — тот же вид, вход не меняется", () => {
    const before = clone(PARTNER_DOGOVOR_VHOD);
    expect(partnerDogovorView(PARTNER_DOGOVOR_VHOD)).toEqual(partnerDogovorView(PARTNER_DOGOVOR_VHOD));
    expect(PARTNER_DOGOVOR_VHOD).toEqual(before);
  });

  it("настоящий экран рисует ровно это: подписи и значения по порядку, скан ссылкой, строка сверки, обе кнопки", () => {
    const html = render(PARTNER_DOGOVOR_VHOD);
    const t = text(html);
    let from = 0;
    for (const [k, v] of PARTNER_DOGOVOR_VID.pola) {
      const at = t.indexOf(`${k} ${v}`, from);
      expect(at, `«${k} ${v}» по порядку`).toBeGreaterThanOrEqual(0);
      from = at + k.length;
    }
    expect(html).toContain(`href="${PARTNER_DOGOVOR_VID.skany[0]!.ssylka}"`);
    expect(t).toContain(`${PARTNER_DOGOVOR_VID.skany[0]!.metka}`);
    expect(t).toContain(PARTNER_DOGOVOR_VID.skany[0]!.imya);
    expect(t).toContain(`Сверка ${PARTNER_DOGOVOR_VID.sverka}`);
    for (const b of ["Изменить", "Загрузить скан"]) expect(t).toContain(b);
    expect(t.match(/появится позже/g)).toHaveLength(2);
  });

  it("данные те же, что в макете: номер, дата, покупатель, ИНН и КПП, скан «28 дек · Подставлено»", () => {
    const pola = new Map(PARTNER_DOGOVOR_VID.pola);
    const maket = new Map<string, string>(PARTNER_DOGOVOR_MAKET.pola);
    expect(pola.get("Номер договора")).toBe(maket.get("Номер"));
    expect(pola.get("Дата договора")).toBe(maket.get("Дата"));
    expect(pola.get("Юр. название")).toBe(maket.get("Покупатель"));
    expect(`${pola.get("ИНН")} / ${pola.get("КПП")}`).toBe(maket.get("ИНН / КПП"));
    expect(pola.get("ЭДО")).toBe(maket.get("ЭДО"));
    expect(pola.get("Цена (ступень)")).toBe(maket.get("Цена (ступень)"));
    expect(PARTNER_DOGOVOR_VID.skany[0]!.imya).toBe(PARTNER_DOGOVOR_MAKET.skan.imya);
    expect(PARTNER_DOGOVOR_VID.skany[0]!.metka).toBe(`${PARTNER_DOGOVOR_MAKET.skan.den} · ${PARTNER_DOGOVOR_MAKET.skan.status}`);
  });

  it("без секретов и настоящих людей: в данных нет почты, телефонов и ключей", () => {
    expect(JSON.stringify(PARTNER_DOGOVOR_VHOD)).not.toMatch(/@|https?:|\+7|token|secret|password/i);
  });

  it("известное расхождение с макетом (находка Z3944): на экране 8 полей и строка «Сверка», в макете 4 поля и подсказки «?»", () => {
    const podpisi = PARTNER_DOGOVOR_VID.pola.map(([k]) => k);
    expect(podpisi).toHaveLength(PARTNER_DOGOVOR_MAKET.pola.length + 4);                  // «ИНН / КПП» разбит на два, плюс ОГРН, адрес, подписант
    for (const k of ["Номер", "Дата", "Покупатель", "ИНН / КПП"]) expect(podpisi).not.toContain(k);
    expect(PARTNER_DOGOVOR_VID.sverka).not.toContain("реквизиты совпали");              // в макете сверка — подсказка «Номер, дата и реквизиты совпали с карточкой»
    expect(text(render(PARTNER_DOGOVOR_VHOD))).not.toContain(PARTNER_DOGOVOR_MAKET.podskazki[0]);
  });
});

describe("partner-dogovor: тест отличает правильное от неправильного (на копиях входа)", () => {
  it("скана нет — вместо списка подсказка, зачем загружать; сверки нет", () => {
    const v = partnerDogovorView({ ...clone(PARTNER_DOGOVOR_VHOD), faily: [] });
    expect(v.skany).toEqual([]);
    expect(v.skanaNet).toBe("Скана нет. Загрузите подписанный договор — номер, дату и реквизиты сверим с карточкой.");
    expect(v.sverka).toBeNull();
    expect(text(render({ ...clone(PARTNER_DOGOVOR_VHOD), faily: [] }))).toContain(v.skanaNet!);
  });

  it("сканы не загрузились — сообщение об ошибке, а не «скана нет»", () => {
    const v = partnerDogovorView({ ...clone(PARTNER_DOGOVOR_VHOD), faily: null });
    expect(v.skanaNet).toBe("Сканы не загрузились — обновите страницу.");
    expect(v.skany).toEqual([]);
  });

  it("договора в карточке нет — номер и дата из запасных, остальное «—»", () => {
    const v = partnerDogovorView({ ...clone(PARTNER_DOGOVOR_VHOD), tekushchee: null, faily: [], fallback: { no: "13", date: "2027-01-05" } });
    expect(v.pola.slice(0, 3)).toEqual([["Номер договора", "13"], ["Дата договора", "5 янв 2027"], ["Юр. название", "—"]]);
    expect(v.pola.slice(3, 8).every(([, x]) => x === "—")).toBe(true);
    expect(partnerDogovorView({ ...clone(PARTNER_DOGOVOR_VHOD), tekushchee: null, faily: [] }).pola[0]).toEqual(["Номер договора", "—"]);
  });

  it("файл убран — имя без ссылки и с пометкой; в списке не больше пяти сканов, новые первыми", () => {
    const v = partnerDogovorView({ ...clone(PARTNER_DOGOVOR_VHOD), faily: [fajl(1, { fileRemoved: true }), ...[2, 3, 4, 5, 6, 7].map((i) => fajl(i))] });
    expect(v.skany).toHaveLength(5);
    expect(v.skany[0]).toEqual({ metka: "28 дек · Подставлено", imya: "Договор № 12 (PDF) · файл убран", ssylka: null });
    expect(v.skany.slice(1).map((s) => s.ssylka)).toEqual([2, 3, 4, 5].map((i) => `/api/admin/partners/p-loft-dom/dogovor/${i}`));
  });

  it("статус скана — теми же словами, что в окне «Договор»: разбор, ждёт решения, отклонён, не разобран", () => {
    const metki = (["razbor", "predlozheno", "otkloneno", "oshibka"] as const).map((s) => partnerDogovorView({ ...clone(PARTNER_DOGOVOR_VHOD), faily: [fajl(1, { status: s })] }).skany[0]!.metka);
    expect(metki).toEqual(["28 дек · Идёт разбор", "28 дек · Ждёт вашего решения", "28 дек · Отклонено", "28 дек · Не разобрано"]);
  });

  it("расхождение скана с карточкой попадает в строку сверки, нет подписи — её в строке нет", () => {
    const f = fajl(1);
    f.stroki![1] = { ...f.stroki![1]!, status: "izmenit", stanet: "2026-12-04" };
    f.podpisan = "net";
    expect(partnerDogovorView({ ...clone(PARTNER_DOGOVOR_VHOD), faily: [f] }).sverka).toBe("совпало: номер договора, ИНН, КПП · расходится: дата договора · подпись: нет");
    const g = fajl(1, { stroki: null, podpisan: null });
    expect(partnerDogovorView({ ...clone(PARTNER_DOGOVOR_VHOD), faily: [g] }).sverka).toBeNull();
  });

  it("строка сверки — по самому новому скану (первому в списке), а не по старому", () => {
    const novyj = fajl(1, { podpisan: "da" });
    const staryj = fajl(2, { podpisan: "net", stroki: novyj.stroki!.slice(0, 1) });
    expect(partnerDogovorView({ ...clone(PARTNER_DOGOVOR_VHOD), faily: [novyj, staryj] }).sverka).toBe(PARTNER_DOGOVOR_VID.sverka);
    expect(partnerDogovorView({ ...clone(PARTNER_DOGOVOR_VHOD), faily: [staryj, novyj] }).sverka).toBe("совпало: номер договора · подпись: нет");
  });

  it("номер партнёра с пробелом и косой чертой в ссылке кодируется — и в виде, и на настоящем экране", () => {
    const v = { ...clone(PARTNER_DOGOVOR_VHOD), partnerId: "p 1/x" };
    expect(partnerDogovorView(v).skany[0]!.ssylka).toBe("/api/admin/partners/p%201%2Fx/dogovor/1");
    expect(render(v)).toContain('href="/api/admin/partners/p%201%2Fx/dogovor/1"');
  });

  it("на настоящем экране сканов не больше пяти, даже если их семь", () => {
    const v = { ...clone(PARTNER_DOGOVOR_VHOD), faily: [1, 2, 3, 4, 5, 6, 7].map((i) => fajl(i)) };
    expect(partnerDogovorView(v).skany).toHaveLength(5);
    expect(render(v).match(/\/dogovor\/\d+"/g)).toHaveLength(5);
  });

  it("ссылка на скан учитывает номер партнёра: другой партнёр — другая ссылка", () => {
    expect(partnerDogovorView({ ...clone(PARTNER_DOGOVOR_VHOD), partnerId: "p-druhoj" }).skany[0]!.ssylka).toBe("/api/admin/partners/p-druhoj/dogovor/1");
    expect(partnerDogovorView(PARTNER_DOGOVOR_VHOD).skany[0]!.ssylka).not.toBe("/api/admin/partners/p-druhoj/dogovor/1");
  });
});
