// Z177-n56 (d1): страница партнёра «Админ → Партнёры → <партнёр>» по макету v2 (владелец 29.12, TG 656: «521 да»).
// Вкладки в адресе `?tab=`, 4 числа ведут на вкладки, «Обзор» — строки-переходы на общем Table/RowCard, телефон на странице скрыт,
// из списка «Партнёры» ушли «Размер» и «Письмо» (Зачем-аудит n67, только то, что в макете).
import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { PARTNER_TABS, maskPhone, shortDay, partnerTab, plural, ruDate, staffLine, sverka, toPay } from "@/lib/admin/partner-page";

const read = (f: string) => readFileSync(path.join(process.cwd(), f), "utf8");

describe("вкладки страницы партнёра", () => {
  it("8 вкладок в порядке макета", () => {
    expect(PARTNER_TABS.map((t) => t.label)).toEqual(["Обзор", "Пакет", "Счета", "Договор", "Доступ", "Подключение сайта", "Загрузки", "Журнал"]);
  });
  it("?tab= → вкладка; пусто и чужое — «Обзор»", () => {
    expect(partnerTab("paket")).toBe("paket");
    expect(partnerTab("zhurnal")).toBe("zhurnal");
    expect(partnerTab("api")).toBe("api");   // «Подключение сайта»: подпись новая, ключ в адресе прежний (владелец TG 870)
    expect(partnerTab(null)).toBe("obzor");
    expect(partnerTab("")).toBe("obzor");
    expect(partnerTab("<script>")).toBe("obzor");
  });
});

describe("дата договора словами страны", () => {
  it("ISO → ДД.ММ.ГГГГ; не дата — как есть", () => {
    expect(ruDate("2026-12-29")).toBe("29 дек 2026");
    expect(ruDate("2027-01-11")).toBe("11 янв 2027");
    expect(ruDate("29.12.2026")).toBe("29.12.2026");
  });
});

describe("телефон на странице скрыт", () => {
  it("видны код страны, первая цифра и две последние пары", () => {
    expect(maskPhone("+7 999 123-45-67")).toBe("+7 9•• •••-45-67");
    expect(maskPhone("79991234567")).toBe("+7 9•• •••-45-67");
  });
  it("номер UK (+44, 12 цифр) — без сдвига: код страны целиком, дальше как у РФ", () => {
    expect(maskPhone("+44 7700 900123")).toBe("+44 7•• •••-01-23");
    expect(maskPhone("447700900123")).not.toContain("900");
  });
  it("короткий или пустой — только точки, цифр не показываем", () => {
    expect(maskPhone("12345")).toBe("•••");
    expect(maskPhone("")).toBe("•••");
  });
});

describe("числа шапки, «Обзора» и вкладок — из одного места", () => {
  it("«К оплате» считает и пополнение, и подписку (a1 №9): только счёт подписки — не 0", () => {
    expect(toPay([], 1, 20)).toEqual({ invoices: 1, qty: 20 });
    expect(toPay([{ qty: 6 }], 0, null)).toEqual({ invoices: 1, qty: 6 });
    expect(toPay([{ qty: 6 }, { qty: 4 }], 1, 20)).toEqual({ invoices: 3, qty: 30 });
    expect(toPay([], 0, 20)).toEqual({ invoices: 0, qty: 0 });
  });
  it("«Доступ и сотрудники»: действующие и у скольких код", () => {
    expect(staffLine([{ active: true, hasCode: true }, { active: true, hasCode: false }, { active: true, hasCode: true }, { active: false, hasCode: true }])).toBe("3 · код у 2");
  });
  it("ключ / ключа / ключей", () => {
    expect([1, 2, 5, 11, 21, 22].map((n) => plural(n, "ключ", "ключа", "ключей"))).toEqual(["ключ", "ключа", "ключей", "ключей", "ключ", "ключа"]);
  });
  it("дата выдачи кода и скана — ДД.ММ; не дата — «—»", () => {
    expect(shortDay("2026-12-20T10:00:00Z")).toBe("20 дек");
    expect(shortDay("2026-12-31T23:30:00Z")).toBe("31 дек");   // по Лондону, не по Москве (там уже 1 янв)
    expect(shortDay(null)).toBe("—");
    expect(shortDay("нет")).toBe("—");
  });
  it("сверка скана: совпало, расходится, подпись; не разобран — null", () => {
    expect(sverka([{ label: "Номер договора", status: "sovpalo" }, { label: "ИНН", status: "sovpalo" }, { label: "КПП", status: "izmenit" }], "da")).toBe("совпало: номер договора, ИНН · расходится: КПП · подпись: есть");
    expect(sverka([{ label: "Юр. название", status: "sovpalo" }, { label: "ОГРН", status: "oshibka" }], null)).toBe("совпало: юр. название · ошибка: ОГРН");
    expect(sverka(null, "da")).toBeNull();
  });
});

describe("страница партнёра — правила интерфейса", () => {
  const P = read("components/lk/PartnerPage.tsx");
  it("375: полоса вкладок прокручивается к выбранной (кадры n56е: «Журнал» был за краем)", () => {
    expect(P).toMatch(/ref=\{tabsBox\}/);
    expect(P).toMatch(/aria-selected=true/);
    expect(P).toMatch(/scrollLeft \+=/);
  });
  it("одна главная кнопка на экране: в шапке «Пополнить пакет»; во вкладках и встроенных «Начислениях» — только второстепенные", () => {
    expect(P.match(/color="primary"/g)?.length).toBe(1);
    expect(read("components/lk/PartnerPanels.tsx")).not.toMatch(/color="primary"/);
    const N = read("components/lk/NachisleniyaView.tsx");
    expect(N).not.toMatch(/color="primary"/);
    expect(N).toContain('color={embedded ? "secondary" : "primary"}');
    expect(P).toContain(">Пополнить пакет</Button>");
    expect(P).toContain("<Dropdown.DotsButton");
  });
  it("«Обзор»: строка и карточка — переход на вкладку через общий href (без onAction и router.push в строке)", () => {
    expect(P).toContain("<Table.Row id={o.t} href={tabHref(o.t)}>");
    expect(P).toContain("<RowCard key={o.t} label={o.name} href={tabHref(o.t)}>");
    expect(P).not.toMatch(/<Table\.Row[^>]*onAction/);
  });
  it("4 числа шапки ведут на свои вкладки", () => {
    for (const [label, t] of [["Осталось", "paket"], ["К оплате", "scheta"], ["Подписка", "scheta"], ["Загрузок, 30 дн", "zagruzki"]])
      expect(P).toContain(`<Stat label="${label}" href={tabHref("${t}")}`);
  });
  it("вкладка — в адресе ?tab=, «Обзор» без параметра", () => {
    expect(P).toContain('const tabHref = (t: PartnerTab) => (t === "obzor" ? pathname : `${pathname}?tab=${t}`);');
    expect(P).toContain("router.replace(tabHref(partnerTab(String(k))), { scroll: false })");
  });
  it("телефона на странице нет в открытом виде", () => {
    expect(P).not.toMatch(/>\s*\{p\.phone\}/);   // в разметку номер не идёт; маску делают вкладки (тест отрисовки)
  });
  it("вкладки «Пакет», «Загрузки», «Журнал» — те же виды с фильтром по партнёру", () => {
    expect(P).toContain("<NachisleniyaView partnerId={partnerId} embedded />");
    expect(P).toContain('<UploadsView key={partnerId} cardBase="/admin/uploads/" partner={partnerId} />');
    expect(P).toContain("<PartnerZhurnal key={p.id} partnerId={p.id} />");
    expect(P).not.toContain("initialQ=");
  });
});

describe("«Партнёры» после Зачем-аудита", () => {
  const L = read("components/lk/PartnersView.tsx");
  it("нет колонок «Размер» и «Письмо», «Пакет» остаётся (как в макете)", () => {
    expect(L).not.toContain('id="size"');
    expect(L).not.toContain('id="mail"');
    expect(L).not.toContain("{p.mail}");
    expect(L).toContain('<Table.Head id="pack" label="Пакет"');
  });
  it("строка «Партнёры» ведёт в карточку, название не усечено «…» (c5 К-7)", () => {
    expect(L).toContain("<Table.Row id={p.id} href={partnerHref(p)}>");
    expect(L).toContain("<RowCard key={p.id} label={p.name} href={partnerHref(p)}>");
    expect(L).toMatch(/const partnerHref = \(p: PartnerItem\) => `\/admin\/partners\/\$\{encodeURIComponent\(p\.id\)\}`/);
    expect(L).not.toMatch(/truncate[^"]*" title=\{p\.name\}/);
    expect(L).toContain('data-testid="partner-name"');
  });
  it("«Начисления» в «···» ведёт на вкладку «Пакет» страницы партнёра", () => {
    expect(L).toContain("href={`/admin/partners/${encodeURIComponent(p.id)}?tab=paket`}>Начисления</Dropdown.Item>");
  });
});

describe("встроенные виды", () => {
  it("Начисления внутри вкладки — без своей шапки «‹ Партнёры» и без второй кнопки остановки", () => {
    const N = read("components/lk/NachisleniyaView.tsx");
    expect(N).toContain('{!embedded && <Link href="/admin/partners"');
    expect(N).toMatch(/\{!embedded && <Button[^\n]*Остановить доступ…/);
  });
  it("во вкладке «Пакет» нет плиток, повторяющих шапку: только строка «Куплено»", () => {
    const N = read("components/lk/NachisleniyaView.tsx");
    expect(N).toContain('data-testid="kupleno"');
    expect(N).toMatch(/\{embedded \? \(\s*<p[^\n]*Куплено/);
  });
  it("Загрузки берут фильтр партнёра из пропса", () => {
    expect(read("components/lk/UploadsView.tsx")).toContain("const base: UploadsQuery = partner ? { ...DEFAULT_QUERY, partner } : DEFAULT_QUERY;");
  });
});

describe("страница партнёра: даты и встроенные «Загрузки» (Z177-n56 находки №1/№4/№7)", () => {
  it("«Ближайший» счёт подписки — «11 янв 2027» и пояснение, почему не в день подписки", () => {
    const page = read("components/lk/PartnerPage.tsx");
    expect(page).toMatch(/data-testid="blizhajshij">\{ruDate\(sub\.nextInvoice\)\}\{sub\.nextNote \?/);
    expect(page).not.toMatch(/\["Ближайший", sub\.nextInvoice \?\? "—"\]/);
  });
  it("даты страницы — вид и пояс «Админа» (Лондон), без своего Europe/Moscow", () => {
    expect(read("lib/admin/partner-page.ts")).toMatch(/from "@\/lib\/admin\/dates"/);
    expect(read("components/lk/DogovorDialog.tsx")).not.toMatch(/Europe\/Moscow/);
    expect(read("components/lk/LedgerTable.tsx")).toContain("const when = admin ? fmtDateTime : whenMsk;");   // Начисления в «Админе» — Лондон, «История» партнёра — Москва
    expect(read("components/lk/SchetaView.tsx")).not.toMatch(/Europe\/Moscow/);
    expect(read("components/lk/PartnerPanels.tsx")).not.toMatch(/ddmm\(/);
  });
  it("встроенные «Загрузки»: без шапки, чисел сайта, фильтра и колонки «Партнёр»; сброс партнёра не снимает", () => {
    const v = read("components/lk/UploadsView.tsx");
    expect(v).toMatch(/const header = partner \? \(/);
    expect(v).toMatch(/\{partner \? null : <div className="hidden grid-cols-4/);
    expect(v).toMatch(/\{partner \? null : <div className="min-w-0 md:w-\[160px\][^\n]*aria-label="Партнёр"/);
    expect(v).toMatch(/\{partner \? null : <Table\.Head id="partner"/);
    expect(v).toMatch(/\{partner \? null : <Table\.Cell className="px-[23] text-secondary"><PartnerCell/);
    expect(v).toMatch(/\{partner \? null : <Row k="Партнёр"/);
    expect(v).toMatch(/setQuery\(base\);/);
    expect(read("components/lk/PartnerPage.tsx")).toMatch(/<UploadsView key=\{partnerId\} cardBase="\/admin\/uploads\/" partner=\{partnerId\} \/>/);
  });
});
