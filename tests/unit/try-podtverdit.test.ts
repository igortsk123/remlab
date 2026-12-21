import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// Экраны подтверждения в мастере /try «как на этажах» (T-20261216-podtverdit; совет 6 `sovetnik/otvet-posle-try-06.md`, вариант 1; владелец TG 6281):
// одна полоса снизу плана — «Совпадает с листом?» · «✎ Исправить» · «✓ Всё верно, подтвердить»; после — «✓ Планировка подтверждена» · ссылка клиента ·
// «Скопировать» (и на телефоне — копирование, без «Поделиться») · «Смотреть в 3D →». Здесь — настоящие функции страницы на заглушках.
const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const cut = (from: string, to: string): string => {
  const i = html.indexOf(from), j = html.indexOf(to, i + 1);
  return i >= 0 && j > i ? html.slice(i, j) : "";
};
const src = cut("const TRP_KEY=", "async function trpCopy(b)");
const copySrc = cut("async function trpCopy(b)", "async function trpConfirm(b)");

type Opts = { en?: boolean; drafts?: number; confirmedAt?: string | null; st?: string; flag?: boolean; search?: string; hash?: string; sheet?: boolean; rooms?: [number, number] };
function env(o: Opts = {}) {
  const store: Record<string, string> = o.flag ? { "tr-pd-ok:JOBJOBJOBJOBJOBJOBJOBJ": "1" } : {};
  const TCF = { st: o.st ?? "idle", ed: { drafts: o.drafts ?? 0, confirmedAt: o.confirmedAt ?? null } };
  const [ready, all] = o.rooms ?? [3, 8];
  const rooms = Array.from({ length: all }, (_, i) => ({ id: "r" + i, contentState: i < ready ? "ready" : "wait" }));
  const g = { search: o.search ?? "?k=x&staryj=1", hash: o.hash ?? "#plan", host: "remont-lab.online", pathname: "/try/JOBJOBJOBJOBJOBJOBJOBJ/tour/", origin: "https://remont-lab.online", went: [] as string[], assign(u: string) { this.went.push(u); }, get href() { return "https://remont-lab.online/try/JOBJOBJOBJOBJOBJOBJOBJ/tour/" + this.search + this.hash; } };
  const opened = { n: 0 };
  const two = { classList: { contains: () => o.sheet === false } };
  const api = new Function("TR_EN", "escHtml", "tcfCount", "TCF", "trJobId", "trCanEdit", "troPanels", "homeRooms", "tcfBarHtml", "tcfPlural", "TRE_TXT", "localStorage", "location", "history", "document", "plan3dOpen", "z44TabyOn", "z44Txt", "trFurnishes",
    `${src}\nreturn {TRP, trpOk, trpBack, trpMark, trpLink, trpShort, trpBar, trpCopyRow, trpV3d};`)(
    () => !!o.en, (s: string) => String(s), () => TCF.ed.drafts, TCF, () => "JOBJOBJOBJOBJOBJOBJOBJ", () => true, () => [1],
    () => rooms, () => '<div data-tcf="run">ход пересчёта</div>', (n: number, en: boolean) => (en ? (n === 1 ? "edit" : "edits") : n % 10 === 1 && n % 100 !== 11 ? "правка" : n % 10 >= 2 && n % 10 <= 4 && (n % 100 < 10 || n % 100 >= 20) ? "правки" : "правок"),
    { _: ["ошибка", "error"], busy: ["занято", "busy"] },
    { getItem: (k: string) => store[k] ?? null, setItem: (k: string, v: string) => { store[k] = v; } }, g, { state: null, replaceState: (_s: unknown, _t: string, u: string) => { g.search = "?" + (u.split("?")[1] ?? "").split("#")[0]; } },
    { getElementById: () => two }, () => { opened.n++; }, () => false, () => "", () => true);   // trFurnishes: все комнаты тут обставляемые; правило — trial-schetchik-komnat.test.ts
  return { ...api, store, g, opened } as { trpCopyRow: (st: string) => string; trpV3d: () => void; opened: { n: number }; TRP: { err: string; auto?: boolean }; trpOk: () => boolean; trpBack: () => boolean; trpMark: () => void; trpLink: () => string; trpShort: () => string; trpBar: () => string; store: Record<string, string>; g: typeof g };
}

describe("экраны подтверждения: источник найден", () => {
  it("функции и копирование в исходнике страницы", () => { expect(src.length).toBeGreaterThan(1500); expect(copySrc.length).toBeGreaterThan(200); });
  it("окна «Поделиться» нет нигде в блоке (владелец TG 6281: на телефоне тоже копирование)", () => {
    expect(src + copySrc).not.toMatch(/navigator\.share|Отправить клиенту|Share/);
    expect(copySrc).toContain("clipboard.writeText");
  });
});

describe("кадр 1 / 6: проверить планировку", () => {
  it("без правок: «Совпадает с листом?», «Исправить», «Всё верно, подтвердить», тихая строка про 3D; значка «Сохранено» нет", () => {
    const h = env().trpBar();
    expect(h).toContain('data-tr-pd="check"');
    expect(h).toContain("Совпадает с листом?");
    expect(h).toContain('data-tr-op="open"');
    expect(h).toContain('data-trp="ok"');
    expect(h).toContain(", подтвердить");
    expect(h).toContain("3D готовим в фоне · комнат готово 3 из 8");
    expect(h).not.toContain("data-trp-saved");
  });
  it("все комнаты готовы — строка «3D готов…», а не счёт", () => {
    expect(env({ rooms: [8, 8] }).trpBar()).toContain("3D готов — посмотрите его после подтверждения");
  });
  it("кадр 6: после сохранения — «✓ Сохранено · N правки» со склонением", () => {
    expect(env({ drafts: 2 }).trpBar()).toContain("✓ Сохранено · 2 правки");
    expect(env({ drafts: 1 }).trpBar()).toContain("✓ Сохранено · 1 правка");
    expect(env({ drafts: 5 }).trpBar()).toContain("✓ Сохранено · 5 правок");
    expect(env({ drafts: 2, en: true }).trpBar()).toContain("✓ Saved · 2 edits");
  });
  it("нет листа рядом — вопрос «Планировка верна?»", () => {
    expect(env({ sheet: false }).trpBar()).toContain("Планировка верна?");
  });
  it("ошибка подтверждения — строка с текстом ошибки над кнопками", () => {
    const e = env(); e.TRP.err = "busy";
    expect(e.trpBar()).toContain('class="err" role="alert">занято');
  });
});

describe("кадр 7: ход пересчёта — прежний", () => {
  it("идёт пересчёт — внутри полосы ход `tcfBarHtml`, кнопок проверки нет", () => {
    const h = env({ st: "run" }).trpBar();
    expect(h).toContain('data-tr-pd="run"'); expect(h).toContain("ход пересчёта");
    expect(h).not.toContain('data-trp="ok"');
  });
});

describe("кадр 7б: подтверждено", () => {
  it("подтверждено сервером: подпись, ссылка, «Скопировать», «Смотреть в 3D →», «Фото комнат догружаются · N из M»; «✎ Исправить» есть (Z105: те же кнопки правки, что до подтверждения и у сотни)", () => {
    const h = env({ confirmedAt: "2026-12-16T23:00:00Z", search: "?k=x&staryj=1&pd=1" }).trpBar();
    expect(h).toContain('data-tr-pd="ok"');
    expect(h).toContain("✓ Планировка подтверждена");
    expect(h).toContain("remont-lab.online/try/JOBJ…/tour");
    expect(h).toContain('data-trp="copy">Скопировать<');
    expect(h).toContain('data-trp="v3d">Смотреть в 3D →');
    expect(h).toContain("Фото комнат догружаются · 3 из 8");
    expect(h).toContain('<button class="p" type="button" data-tr-op="open">✎ Исправить</button>');   // Z105: кнопка правки есть и на подтверждённой планировке
    expect(h).not.toMatch(/Отправить/);
  });
  it("EN: «Copy link», «View in 3D», «Layout confirmed»; кириллицы нет", () => {
    const h = env({ en: true, confirmedAt: "x", search: "?pd=1" }).trpBar();
    expect(h).toContain("Copy link"); expect(h).toContain("View in 3D →"); expect(h).toContain("✓ Layout confirmed");
    expect(h).toContain("Room photos are still loading · 3 of 8");
    expect(h).not.toMatch(/[А-Яа-яЁё]/);
  });
  it("EN кадр 1 — тоже без кириллицы", () => {
    expect(env({ en: true, drafts: 2 }).trpBar()).not.toMatch(/[А-Яа-яЁё]/);
  });
  it("все комнаты готовы — «Всё готово — клиент увидит тур по этой ссылке»", () => {
    expect(env({ confirmedAt: "x", search: "?pd=1", rooms: [8, 8] }).trpBar()).toContain("Всё готово — клиент увидит тур по этой ссылке");
  });
  it("метка только в этом браузере (подтверждено без пересчёта) тоже даёт 7б", () => {
    expect(env({ flag: true, search: "?pd=1" }).trpBar()).toContain('data-tr-pd="ok"');
  });
  it("новые правки после подтверждения возвращают кадр 6", () => {
    const h = env({ confirmedAt: "x", flag: true, drafts: 1, search: "?pd=1" }).trpBar();
    expect(h).toContain('data-tr-pd="check"'); expect(h).toContain("✓ Сохранено · 1 правка");
  });
});

describe("адрес оболочки `?staryj=1#plan` — вид решает подтверждение, не адрес (Z105-Б)", () => {
  it("подтверждённая (сотня: `confirmedAt` с сервера) по адресу оболочки без `pd=1` — полоса «ok» с «✎ Исправить», как у /try после «Всё верно»", () => {
    const e = env({ confirmedAt: "x", search: "?k=x&staryj=1", hash: "#plan" });
    expect(e.trpBack()).toBe(false);
    const h = e.trpBar();
    expect(h).toContain('data-tr-pd="ok"');
    expect(h).toContain("✓ Планировка подтверждена"); expect(h).toContain('data-tr-op="open"');
    expect(h).toContain("Скопировать"); expect(h).toContain("Смотреть в 3D");
  });
  it("не подтверждённая по адресу оболочки — «check» («Планировка верна?»), комнаты не открывают 3D", () => {
    const e = env({ search: "?k=x&staryj=1", hash: "#plan" });
    expect(e.trpBack()).toBe(true);
    expect(e.trpBar()).toContain('data-tr-pd="check"');
  });
  it("«Всё верно» ставит `pd=1` в адрес и метку в браузер → 7б без перезагрузки смысла", () => {
    const e = env({ search: "?k=x&staryj=1", hash: "#plan" });
    e.trpMark();
    expect(e.g.search).toContain("pd=1"); expect(e.store["tr-pd-ok:JOBJOBJOBJOBJOBJOBJOBJ"]).toBe("1");
    expect(e.trpBack()).toBe(false); expect(e.trpOk()).toBe(true);
    expect(e.trpBar()).toContain('data-tr-pd="ok"');
  });
  it("без `?staryj=1#plan` (обычный вход) — не «возврат»", () => {
    expect(env({ search: "?k=x", hash: "" }).trpBack()).toBe(false);
  });
});

describe("ссылка клиента", () => {
  it("без ключа правки `k` и служебного, с `quiz=1` — как у «Ссылка покупателю» оболочки", () => {
    const e = env({ search: "?k=SECRETSECRETSECRETSECRE&staryj=1" });
    expect(e.trpLink()).toBe("https://remont-lab.online/try/JOBJOBJOBJOBJOBJOBJOBJ/tour?quiz=1");
    expect(e.trpLink()).not.toMatch(/k=|staryj/);
  });
});

// Z42 (владелец TG 6400/6401/6403): во время хода «3D-план строится → Расставляем мебель → Готово» уже есть «Скопировать ссылку на тур» и пояснение
describe("Z42: копирование ссылки в ходе", () => {
  it("идёт ход: ход пересчёта + кнопка «Скопировать ссылку на тур» + «3D-тур будет готов через пару минут…»", () => {
    const h = env({ st: "run" }).trpBar();
    expect(h).toContain('data-tr-pd="run"'); expect(h).toContain("ход пересчёта");
    expect(h).toContain('data-trp="copy">Скопировать ссылку на тур<');
    expect(h).toContain("3D-тур будет готов через пару минут. Можно скопировать ссылку, не дожидаясь завершения");
    expect(h).not.toContain('data-trp="ok"');
  });
  it("EN: «Copy tour link» и пояснение по-английски, кириллицы нет (ход заглушён — без неё)", () => {
    const h = env({ st: "run", en: true }).trpCopyRow("run");
    expect(h).toContain("Copy tour link"); expect(h).toContain("The 3D tour will be ready in a couple of minutes");
    expect(h).not.toMatch(/[А-Яа-яЁё]/);
  });
  it("«Готово» до перезагрузки — только кнопка, без «будет готов»; «не получилось» и покой — ничего", () => {
    const e = env();
    expect(e.trpCopyRow("done")).toContain('data-trp="copy"'); expect(e.trpCopyRow("done")).not.toContain("будет готов");
    expect(e.trpCopyRow("fail")).toBe(""); expect(e.trpCopyRow("idle")).toBe("");
    expect(env({ st: "fail" }).trpBar()).not.toContain('data-trp="copy"');
  });
  it("копирует ту же ссылку клиента: без `k` и служебного, с `quiz=1`", () => {
    const e = env({ st: "run", search: "?k=SECRETSECRETSECRETSECRE&staryj=1" });
    expect(e.trpLink()).toBe("https://remont-lab.online/try/JOBJOBJOBJOBJOBJOBJOBJ/tour?quiz=1");
  });
  it("кнопка копирования возвращает свою подпись, не «Скопировать»", () => {
    expect(copySrc).toContain("l0=b.textContent"); expect(copySrc).toContain("b.textContent=l0");
    expect(copySrc).not.toMatch(/b\.textContent=T\('Скопировать'/);
  });
});

// Z43 (владелец TG 6404): «Смотреть в 3D» после хода открывает НОВЫЙ дизайн тура, а не прежний (`staryj=1`)
describe("Z43: «Смотреть в 3D» → новый дизайн", () => {
  it("с адреса оболочки `?staryj=1&pd=1&vkladka=plan#plan` уходит на тот же тур без staryj/otkat/pd/vkladka и без #plan; k и lang остаются", () => {
    const e = env({ search: "?lang=ru&k=SECRETSECRETSECRETSECRE&vkladka=plan&staryj=1&otkat=1&pd=1", hash: "#plan" });
    e.trpV3d();
    expect(e.g.went).toEqual(["https://remont-lab.online/try/JOBJOBJOBJOBJOBJOBJOBJ/tour/?lang=ru&k=SECRETSECRETSECRETSECRE"]);
    expect(e.opened.n).toBe(0);
  });
  it("адрес без `staryj=1` (выключатель дизайна/откат) — прежнее окно 3D этой страницы, перехода нет", () => {
    const e = env({ search: "?lang=ru&k=x&pd=1", hash: "" });
    e.trpV3d();
    expect(e.g.went).toEqual([]); expect(e.opened.n).toBe(1);
  });
  it("обработчик кнопки зовёт trpV3d, а не plan3dOpen напрямую", () => {
    expect(html).toContain("else if(a==='v3d')trpV3d();");
    expect(html).not.toContain("else if(a==='v3d')plan3dOpen();");
  });
});

describe("клик по комнате на экране «Проверка планировки» (сотня, staryj=1#plan)", () => {
  it("open() комнаты возвращается первой строкой, пока trpBack() — до «Подтвердить» ни 3D, ни окно комнаты", () => {
    const i = html.indexOf("const open=()=>{");
    expect(i).toBeGreaterThan(0);
    expect(html.slice(i, i + 200).replace(/\s+/g, "")).toContain("constopen=()=>{if(trpBack())return;");
  });
});

describe("концевые ручки куска стены: стрелки вдоль стены (владелец TG 6742–6744)", () => {
  it("у каждой концевой ручки свой треугольник data-tr-piece-arr, наружу вдоль оси, в разные стороны", () => {
    const i = html.indexOf("data-tr-piece-arr");
    expect(i).toBeGreaterThan(0);
    const s = html.slice(i - 900, i + 100).replace(/\s+/g, "");
    expect(s).toContain("pe.forEach((q,i)=>{constsg=i?1:-1,u=[du[0]*sg,du[1]*sg]");
    expect(s).toContain("troPieceEndPt(W.piece,i)");
    expect(html.match(/data-tr-piece-arr/g)!.length).toBe(1);
  });
  it("рисунок плана не обрезает стрелки у края (overflow:visible у svg редактора)", () => {
    expect(html).toContain(".tr-op-wrap svg{touch-action:none;-webkit-user-select:none;user-select:none;overflow:visible}");
  });
});
