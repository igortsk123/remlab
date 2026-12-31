// Z3019 (задача плана Астры № 106, О8): ФИКСАЦИЯ ДЕЙСТВУЮЩИХ ФУНКЦИЙ ПАРТНЁРОВ «Админ → Партнёры» ДО переноса в общую рамку (§4.2, §5 плана ЛК).
// Что считается: каждое действие списка (`/admin/partners`) и карточки (`/admin/partners/<id>`) — кнопка/пункт меню/ссылка, КУДА она ведёт или КАКОЕ окно открывает,
// какие ручки зовёт экран и какими методами отвечают ручки. Перенос в рамку может менять вид, но не убирать функцию: пропало действие, поменялась привязка
// «пункт → окно», пропала вкладка или метод ручки — красный тест с названием действия. Добавлять новое можно (проверки — «есть», не «ровно»).
// Тест СТРУКТУРЫ: исходники экранов читаются как текст (в проекте нет jsdom, экраны грузят данные в эффекте), панели вкладок и шапка списка — настоящая отрисовка.
// Логику статусов/«хватит на»/писем держат `lk-admin-partners.test.ts`, `lk-admin-card-db.test.ts`; кадры и вкладки — `z177-n56-*`; здесь — перечень действий.
import * as React from "react";
import { createElement } from "react";
import { readFileSync } from "node:fs";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

vi.stubGlobal("React", React);   // vitest собирает .tsx классическим JSX — React нужен глобально

import { ApiPanel, DogovorPanel, DostupPanel } from "@/components/lk/PartnerPanels";
import { PartnersView } from "@/components/lk/PartnersView";
import { PARTNER_TABS, partnerTab } from "@/lib/admin/partner-page";
import { STATUS_LABEL } from "@/lib/admin/partners-view";
import type { AccessStaff } from "@/lib/admin/login-access";
import type { PredelyInfo } from "@/lib/admin/predely";
import type { FajlItem } from "@/lib/partner/dogovor-repo";

const read = (p: string) => readFileSync(p, "utf8");
const text = (html: string) => html.replace(/<[^>]*>/g, " ").replace(/\s+/g, " ");
const noop = () => undefined;

/** Открывающий тег + содержимое элемента, в котором стоит подпись: от ближайшего `open` перед подписью до конца подписи. */
function around(src: string, label: string, open: string, last = false): string {
  const i = last ? src.lastIndexOf(label) : src.indexOf(label);
  if (i < 0) return "";
  const j = src.lastIndexOf(open, i);
  return j < 0 ? "" : src.slice(j, i + label.length);
}

const VIEW = read("components/lk/PartnersView.tsx");
const SCREEN = read("components/lk/PartnersScreen.tsx");
const PAGE = read("components/lk/PartnerPage.tsx");

describe("список партнёров — действия строки и шапки", () => {
  // пункт меню «⋯» → что он делает (обработчик, который передаёт PartnersScreen, или переход)
  const MENU: [string, RegExp][] = [
    [">Вход в кабинет</Dropdown.Item>", /onAction=\{\(\) => onAccess\(p\)\}/],
    [">Изменить пакет</Dropdown.Item>", /onAction=\{\(\) => onEdit\(p\)\}/],
    [">Пределы API</Dropdown.Item>", /onAction=\{\(\) => onPredely\(p\)\}/],
    [">Начисления</Dropdown.Item>", /href=\{`\/admin\/partners\/\$\{encodeURIComponent\(p\.id\)\}\?tab=paket`\}/],
    [">Выставленные счета</Dropdown.Item>", /href="\/admin\/scheta"/],
    ['{p.stopped ? "Вернуть доступ" : "Остановить доступ…"}', /onAction=\{\(\) => onStop\(p\)\}/],
  ];
  for (const [label, how] of MENU) {
    it(`меню «⋯»: «${label.replace(/[<>/]|Dropdown\.Item/g, "")}» — ${how.source.slice(0, 40)}…`, () => {
      expect(around(VIEW, label, "<Dropdown.Item"), `нет пункта ${label}`).toMatch(how);
    });
  }

  it("пункт остановки — «Вернуть доступ» у остановленного партнёра и «Остановить доступ…» у действующего", () => {
    expect(VIEW).toMatch(/p\.stopped \? "Вернуть доступ" : "Остановить доступ…"/);
  });

  it("меню подписано «Действия: <имя>» (доступность) и есть и в строке таблицы, и в карточке на телефоне", () => {
    expect(VIEW).toContain("aria-label={`Действия: ${p.name}`}");
    expect(VIEW.match(/<RowMenu /g)?.length).toBe(2);
    expect(VIEW).toMatch(/<RowMenu p=\{p\} onAccess=\{onAccess\} onEdit=\{onEdit\} onPredely=\{onPredely\} onStop=\{onStop\} \/>/);   // ПК — все пункты
    expect(VIEW).toMatch(/<RowMenu p=\{p\} up onPredely=\{onPredely\} onStop=\{onStop\} \/>/);                                         // телефон: «Изменить» и «Вход» вынесены кнопками
  });

  it("строка таблицы и карточка телефона ведут на страницу партнёра", () => {
    expect(VIEW).toContain("const partnerHref = (p: PartnerItem) => `/admin/partners/${encodeURIComponent(p.id)}`;");
    expect(VIEW).toMatch(/<Table\.Row id=\{p\.id\} href=\{partnerHref\(p\)\}>/);
    expect(VIEW).toMatch(/<RowCard key=\{p\.id\} label=\{p\.name\} href=\{partnerHref\(p\)\}>/);
  });

  it("телефон: кнопки «Изменить» (пакет) и «Вход» (в кабинет) с подписью «…: <имя>»", () => {
    expect(around(VIEW, "Изменить\n", "<Button")).toMatch(/onPress=\{\(\) => onEdit\(p\)\}[^>]*aria-label=\{`Изменить пакет: \$\{p\.name\}`\}/);
    expect(around(VIEW, "Вход\n", "<Button")).toMatch(/onPress=\{\(\) => onAccess\(p\)\}[^>]*aria-label=\{`Вход в кабинет: \$\{p\.name\}`\}/);
  });

  it("поиск по названию (без учёта регистра) и фильтр пакета «Все / Тестовые / Платные»", () => {
    expect(VIEW).toContain('placeholder="Название партнёра"');
    expect(VIEW).toMatch(/\(pack === "all" \|\| p\.mode === pack\) && \(!q \|\| p\.name\.toLowerCase\(\)\.includes\(q\)\)/);
    for (const o of ['label: "Все пакеты", value: "all"', 'label: "Тестовые", value: "test"', 'label: "Платные", value: "live"']) expect(VIEW).toContain(o);
  });

  it("состояния списка: загрузка, ошибка с «Повторить», пусто, «ничего не найдено», заявка на пополнение в строке", () => {
    for (const s of ["Загружаем партнёров…", "Не получилось загрузить партнёров", "Повторить", "Партнёров пока нет", "Ничего не найдено — измените название или пакет.", "Не удалось обновить список."]) expect(VIEW, s).toContain(s);
    expect(VIEW).toMatch(/Счёт № \$\{p\.request\.nomer\} на \$\{num\(p\.request\.qty\)\}/);
    expect(VIEW).toContain("Заявка на ${num(p.request.qty)}");
  });

  it("список читает GET /api/admin/partners без кэша; колонки таблицы и четыре статуса", () => {
    expect(VIEW).toContain('fetch("/api/admin/partners", { cache: "no-store" })');
    for (const h of ["Партнёр", "Пакет", "Осталось", "Хватит на", "Статус"]) expect(VIEW, h).toContain(`label="${h}"`);
    expect(STATUS_LABEL).toEqual({ active: "Активен", low: "Мало осталось", exhausted: "Пакет закончился", stopped: "Остановлен" });
  });

  it("шапка отрисовывается: заголовок «Партнёры», «Добавить партнёра» — только когда страница передала действие", () => {
    const withAdd = text(renderToStaticMarkup(createElement(PartnersView, { onAdd: noop })));
    const without = text(renderToStaticMarkup(createElement(PartnersView, {})));
    expect(withAdd).toContain("Партнёры");
    expect(withAdd).toContain("Добавить партнёра");
    expect(without).toContain("Партнёры");
    expect(without).not.toContain("Добавить партнёра");
  });

  it("экран «Партнёры» связывает действия с окнами и перечитывает список после каждого", () => {
    expect(SCREEN).toMatch(/onAdd=\{\(\) => setTarget\(\{ kind: "add" \}\)\}/);
    expect(SCREEN).toMatch(/onEdit=\{\(p\) => setTarget\(\{ kind: "edit", partner: p \}\)\}/);
    expect(SCREEN).toMatch(/onAccess=\{setAccess\}/);
    expect(SCREEN).toMatch(/onPredely=\{setPredely\}/);
    expect(SCREEN).toMatch(/onStop=\{\(p\) => setStop\(\{ id: p\.id, name: p\.name, stopped: p\.stopped \}\)\}/);
    for (const dlg of ["<StopDialog", "<PredelyDialog", "<AccessDialog", "<PackageDialog"]) expect(SCREEN, dlg).toContain(dlg);
    expect(SCREEN.match(/setReloadKey\(\(k\) => k \+ 1\)/g)?.length).toBeGreaterThanOrEqual(4);   // остановка, пределы, вход, пакет
    expect(SCREEN).toContain("Партнёр добавлен");
    expect(SCREEN).toContain("Пакет сохранён");
  });
});

describe("карточка партнёра — действия шапки, вкладок и окон", () => {
  it("«Пополнить пакет» — главная кнопка шапки, открывает окно пакета", () => {
    expect(around(PAGE, ">Пополнить пакет<", "<Button")).toMatch(/color="primary"[^>]*onPress=\{\(\) => setDlg\("package"\)\}/);
  });

  it("меню «···» шапки: «Вход в кабинет», «Выставить счёт», остановка/возврат доступа", () => {
    expect(around(PAGE, ">Вход в кабинет</Dropdown.Item>", "<Dropdown.Item")).toContain('onAction={() => setDlg("access")}');
    expect(around(PAGE, ">Выставить счёт</Dropdown.Item>", "<Dropdown.Item")).toContain('onAction={() => setDlg("invoice")}');
    expect(around(PAGE, '{p.stopped ? "Вернуть доступ" : "Остановить доступ…"}', "<Dropdown.Item", true)).toContain('onAction={() => setDlg("stop")}');
    expect(PAGE).toMatch(/p\.stopped \? "Вернуть доступ" : "Остановить доступ…"/);
  });

  it("четыре числа шапки ведут каждое на свою вкладку", () => {
    const stats: [string, string][] = [["Осталось", "paket"], ["К оплате", "scheta"], ["Подписка", "scheta"], ["Загрузок, 30 дн", "zagruzki"]];
    for (const [label, tab] of stats) expect(around(PAGE, `<Stat label="${label}" href={tabHref("${tab}")}`, "<Stat"), label).toBeTruthy();
  });

  it("вкладки в адресе ?tab=: Обзор, Пакет, Счета, Договор, Доступ, Подключение сайта, Загрузки, Журнал; незнакомая — «Обзор»", () => {
    expect(PARTNER_TABS.map((t) => `${t.id}:${t.label}`)).toEqual(["obzor:Обзор", "paket:Пакет", "scheta:Счета", "dogovor:Договор", "dostup:Доступ", "api:Подключение сайта", "zagruzki:Загрузки", "zhurnal:Журнал"]);
    expect(partnerTab("scheta")).toBe("scheta");
    expect(partnerTab("чужая")).toBe("obzor");
    expect(partnerTab(null)).toBe("obzor");
    expect(PAGE).toContain("router.replace(tabHref(partnerTab(String(k))), { scroll: false })");
  });

  it("«Обзор»: переходы в семь разделов и кнопка остановки/возврата доступа внизу", () => {
    for (const t of ["paket", "scheta", "dogovor", "dostup", "api", "zagruzki", "zhurnal"]) expect(PAGE, t).toContain(`{ t: "${t}", name:`);
    expect(PAGE).toContain('<div>{stopBtn}</div>');
    expect(PAGE).toMatch(/<Button size="md" color=\{p\.stopped \? "secondary" : "secondary-destructive"\}[^>]*onPress=\{\(\) => setDlg\("stop"\)\}>/);
  });

  it("вкладка «Пакет»: «Изменить» (окно пакета) и журнал начислений", () => {
    expect(around(PAGE, ">Изменить</Button>", "<Section title=\"Пакет\"")).toContain('onPress={() => setDlg("package")}');
    expect(PAGE).toContain("<NachisleniyaView partnerId={partnerId} embedded />");
  });

  it("вкладка «Счета»: подписка («Изменить» → /admin/podpiski), «Выставить счёт», «Ждут оплаты», «Все счета» → /admin/scheta", () => {
    expect(PAGE).toContain('<Button size="sm" color="secondary" href="/admin/podpiski">Изменить</Button>');
    expect(PAGE).toContain('<Section title="Ждут оплаты" action={<Button size="sm" color="secondary" onPress={() => setDlg("invoice")}>Выставить счёт</Button>}>');
    expect(PAGE).toMatch(/<Link href="\/admin\/scheta"[^>]*>Все счета<\/Link>/);
    expect(PAGE).toContain('Section title="Подписка"');
  });

  it("вкладки «Договор», «Доступ», «Подключение сайта», «Загрузки», «Журнал» подключены с теми же действиями", () => {
    expect(PAGE).toMatch(/dogovor: <DogovorPanel partnerId=\{partnerId\}[^\n]*onEdit=\{\(\) => setDlg\("dogovor"\)\} \/>/);
    expect(PAGE).toContain('dostup: <DostupPanel phone={p.phone} hasCode={p.hasCode} tgBound={p.tgBound} staff={access?.staff ?? null} onIssue={() => setDlg("access")} />');
    expect(PAGE).toContain('api: <ApiPanel predely={predely} onEdit={() => setDlg("predely")} />');
    expect(PAGE).toContain('<UploadsView key={partnerId} cardBase="/admin/uploads/" partner={partnerId} />');
    expect(PAGE).toContain("<PartnerZhurnal key={p.id} partnerId={p.id} />");
  });

  it("шесть окон карточки на месте; после изменения страница перечитывается и показывает строку о результате", () => {
    for (const d of ["<PackageDialog", "<AccessDialog", "<DogovorDialog", "<PredelyDialog", "<StopDialog", "<IssueInvoiceDialog"]) expect(PAGE, d).toContain(d);
    expect(PAGE).toContain('const [dlg, setDlg] = useState<null | "package" | "access" | "dogovor" | "predely" | "stop" | "invoice">(null);');
    expect(PAGE).toContain("setReloadKey((k) => k + 1)");
    expect(PAGE).toMatch(/Пакет сохранён: осталось \$\{num\(s\.remaining\)\} из \$\{num\(s\.size\)\}\./);
    expect(PAGE).toContain('changed("Счёт выставлен.")');
  });

  it("страница грузит шесть ручек (партнёры, подписки, загрузки за 30 дней, вход, пределы, договор); не загрузилась — «Повторить», нет партнёра — «Партнёр не найден»", () => {
    for (const u of ['fetch("/api/admin/partners", opt)', 'fetch("/api/admin/podpiski", opt)', "fetch(`/api/admin/uploads?partner=${id}&period=30d`, opt)",
      "fetch(`/api/admin/partners/${id}/access`, opt)", "fetch(`/api/admin/partners/${id}/predely`, opt)", "fetch(`/api/admin/partners/${id}/dogovor`, opt)"]) expect(PAGE, u).toContain(u);
    for (const s of ["Партнёр не найден", "Не получилось загрузить партнёра", "Повторить", "‹ Партнёры"]) expect(PAGE, s).toContain(s);
    expect(PAGE).toContain('href="/admin/partners"');
  });
});

describe("вкладки карточки — отрисовка действий", () => {
  const staff: AccessStaff[] = [
    { id: 1, name: "Ирина К.", phone: "+7 999 123-45-67", role: "admin", roleLabel: "Администратор", active: true, tgBound: true, hasCode: true, codeAt: "2026-12-20T10:00:00Z" },
    { id: 2, name: "Павел М.", phone: "+7 999 765-11-02", role: "accountant", roleLabel: "Бухгалтер", active: true, tgBound: false, hasCode: false, codeAt: null },
    { id: 3, name: "Олег Н.", phone: null, role: "agent", roleLabel: "Агент", active: false, tgBound: false, hasCode: false, codeAt: null },
  ];
  it("«Доступ»: «Выдать код» у администратора, «Новый код» у сотрудника с кодом, «Выдать код» у без кода; без телефона или отключённому — кнопка недоступна", () => {
    const html = renderToStaticMarkup(createElement(DostupPanel, { phone: "+7 999 123-45-67", hasCode: true, tgBound: true, staff, onIssue: noop }));
    expect(html).toContain('aria-label="Новый код: Ирина К."');
    expect(html).toContain('aria-label="Выдать код: Павел М."');
    expect(html).toMatch(/aria-label="Выдать код: Олег Н\."[^>]*disabled|disabled[^>]*aria-label="Выдать код: Олег Н\."/);
    expect(text(html)).toContain("Администратор");
    expect(text(html)).toContain("Выдать код");
  });

  it("«Подключение сайта»: «Изменить» пределы", () => {
    const predely = { ok: true, own: { concurrent: 40, keys: null, rate10: 300 }, now: { concurrent: 40, keys: 5, rate10: 300 }, defaults: { concurrent: 10, keys: 5, rate10: null }, activeKeys: 2 } as unknown as PredelyInfo;
    const t = text(renderToStaticMarkup(createElement(ApiPanel, { predely, onEdit: noop })));
    expect(t).toContain("Пределы");
    expect(t).toContain("Изменить");
  });

  it("«Договор»: «Изменить», «Загрузить скан» и скан ссылкой на файл партнёра", () => {
    const faily = [{ id: 7, name: "dogovor.pdf", mime: "application/pdf", size: 1, uploadedAt: "2026-12-02T09:00:00Z", status: "predlozheno", fileRemoved: false, error: null, costUsd: null, podpisan: "da", stroki: [], predupr: null, appliedAt: null, appliedFields: null }] as unknown as FajlItem[];
    const html = renderToStaticMarkup(createElement(DogovorPanel, { partnerId: "p-1", tekushchee: null, faily, fallback: { no: "12/2026", date: "2026-12-01" }, onEdit: noop }));
    expect(text(html)).toContain("Изменить");
    expect(text(html)).toContain("Загрузить скан");
    expect(html).toContain('href="/api/admin/partners/p-1/dogovor/7"');
    expect(html).toContain(" download");
    expect(text(html)).toContain("12/2026");        // нет полей карточки — берётся номер из «партнёра»
  });
});

describe("ручки партнёров — методы", () => {
  // путь → методы, которыми ответчик отвечает сегодня (убрать любой — функция пропала)
  const ROUTES: [string, string[]][] = [
    ["app/api/admin/partners/route.ts", ["GET", "POST"]],                         // список; добавить партнёра
    ["app/api/admin/partners/[id]/package/route.ts", ["POST"]],                   // изменить пакет
    ["app/api/admin/partners/[id]/access/route.ts", ["GET", "POST"]],             // вход: сотрудники, коды
    ["app/api/admin/partners/[id]/dostup/route.ts", ["POST"]],                    // остановить / вернуть доступ
    ["app/api/admin/partners/[id]/predely/route.ts", ["GET", "POST"]],            // пределы API
    ["app/api/admin/partners/[id]/dogovor/route.ts", ["GET", "POST"]],            // договор и сканы
    ["app/api/admin/partners/[id]/dogovor/[scanId]/route.ts", ["GET", "POST"]],   // файл скана; решение по скану
    ["app/api/admin/partners/[id]/nachisleniya/route.ts", ["GET", "POST"]],       // журнал начислений; «Оплата пришла», корректировка
    ["app/api/admin/partners/[id]/schetchiki/route.ts", ["GET"]],                 // счётчики
  ];
  for (const [path, methods] of ROUTES) {
    it(`${path.replace("app/api/admin/partners", "…/partners")}: ${methods.join(" + ")}`, () => {
      const src = read(path);
      const have = [...src.matchAll(/^export async function (GET|POST|PUT|PATCH|DELETE)\b/gm)].map((m) => m[1]);
      for (const m of methods) expect(have, `нет ${m}`).toContain(m);
    });
  }

  it("каждая ручка закрыта входом в «Админ» (чужому — 404 без намёка)", () => {
    for (const [path] of ROUTES) expect(read(path), path).toMatch(/isAdminRequest|adminActorOfRequest|requireAdmin/);
  });

  it("окна зовут свои ручки: пакет (добавить/изменить), вход, пределы, договор, начисления, остановка доступа", () => {
    expect(read("components/lk/PackageDialog.tsx")).toMatch(/edit \? `\/api\/admin\/partners\/\$\{encodeURIComponent\(edit\.id\)\}\/package` : "\/api\/admin\/partners"/);
    expect(read("components/lk/AccessDialog.tsx")).toContain("/api/admin/partners/${encodeURIComponent(partner.id)}/access");
    expect(read("components/lk/PredelyDialog.tsx")).toContain("/api/admin/partners/${encodeURIComponent(partner.id)}/predely");
    expect(read("components/lk/DogovorDialog.tsx")).toContain("/api/admin/partners/${encodeURIComponent(partner.id)}/dogovor");
    const nd = read("components/lk/NachisleniyaDialogs.tsx");
    expect(nd).toContain('{ action: "paid", invoiceId: inv.id, paidOn: date, payNo }');
    expect(nd).toContain('{ action: "adjust", qty, reason, key: key.current }');
    expect(nd).toContain("/api/admin/partners/${encodeURIComponent(target.id)}/dostup");
  });
});
