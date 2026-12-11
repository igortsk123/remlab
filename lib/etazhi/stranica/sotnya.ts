// «Доработать» на странице сотни (T-20261211-dorabotka; слово владельца TG 5196: выделить область на плане, написать свободным текстом, что не так,
// отправить редактируемым запросом). Вид и шаги — совет 262: кнопка «✎ Доработать» в шапке колонки «Планировка», выбор области, ожидание,
// «Было — ваш лист (фото) | Стало», «Оставить / Отменить / Доработать ещё», история ⟲ с возвратом.
//
// Что на странице: колонки `#pgTwo` (фото | наш план) прячутся, на их месте — панель `#dsot`; закрыли — всё как было. Рамку тянут по рисунку плана
// (SVG из plan.json версии, `narisovat`), её зеркало показано на фото листа. Состояние — на сервере (`/api/etazhi/dorabotka`): перезагрузка и другие
// вкладки его не теряют. «Оставить» перезагружает страницу: ранняя подмена в шапке шаблона берёт данные листа оставленной версии (`?tur=1`).
// Нет ключа `?o=`, встройка, выключатель `tur-ekran.json#dorabotka` или ручка отвечает «нет такого» — страница как была.

import type { DorabotkaRuchnaya } from "@/contracts/etazhi-dorabotka";
import { sdelatApi, type Api, type ListSostoyanie, type Oblast, type Postavleno, type Zapis } from "@/lib/etazhi/stranica/api";
import { el, kogda, knopka, LIMIT_TEKST } from "@/lib/etazhi/stranica/dom";
import { ekranOshibka, vsplyvashka } from "@/lib/etazhi/stranica/ekrany";
import { ramkaNaFoto } from "@/lib/etazhi/stranica/dorabotka-foto";
import { prichinaOtkaza } from "@/lib/etazhi/stranica/dorabotka-otmetki";
import { ekranSravnenieFoto } from "@/lib/etazhi/stranica/dorabotka-sravnenie-foto";
import { idIzAdresa } from "@/lib/etazhi/stranica/dorabotka-sotni";
import { narisovatPervuyu, planVersiiIz, zagruzitPlanVersii1, type PlanVersii } from "@/lib/etazhi/stranica/dorabotka-sotni-versiya1";
import { oblastSvg } from "@/lib/etazhi/stranica/dorabotka-sotni-risunok";
import { podskazkaTeksta, schyotchik, tekstGodnyj } from "@/lib/etazhi/stranica/dorabotka-tekst";
import { VES } from "@/lib/etazhi/stranica/geom";
import { narisovat, type Uroven } from "@/lib/etazhi/stranica/risunok";
import { stsena, vesPlan, type Vybor } from "@/lib/etazhi/stranica/stsena";
import { pustoj, type Chernovik } from "@/lib/etazhi/stranica/vybor";
import CFG from "@/lib/etazhi/dorabotka.json";

type Rezhim = "vybor" | "zhdem" | "srav" | "oshibka" | null;
type Osnova = { urovni: Uroven[]; plan: unknown };

const idyot = (s: string): boolean => s === "queued" || s === "running";
const SVOI = "etazhi-dorabotka-svoi";

async function pogodit<T>(chto: () => T | null, ms = 15000): Promise<T | null> {
  for (let t = 0; t < ms; t += 150) {
    const x = chto();
    if (x) return x;
    await new Promise((r) => setTimeout(r, 150));
  }
  return chto();
}

/** Перезагрузка вынесена, чтобы её можно было подменить. */
const obnovitStranicu = (): void => location.reload();

export async function zapustitSotnyu(css: string, stili: string): Promise<void> {
  const w = window as unknown as { __EMBED?: unknown; __TOUR_EKRAN?: Record<string, unknown> };
  const key = new URLSearchParams(location.search).get("o");
  const list = idIzAdresa(location.search);
  const m = /^\/test\/([a-z0-9-]{1,60})\//.exec(location.pathname);
  if (!key || !list || !m || w.__EMBED || w.__TOUR_EKRAN?.dorabotka !== true) return;
  const stranica = m[1]!;
  const api = sdelatApi(stranica, key);
  if (!(await api.stranica())) return;                          // выключено или чужой ключ — кнопки нет
  const cap = await pogodit(() => document.querySelector<HTMLElement>(".pg-our .pg-cap"));
  const dva = document.getElementById("pgTwo");
  if (!cap || !dva) return;
  document.head.append(el("style", {}, stili));
  sdelatSotnyu({ api, stranica, key, list, css, cap, dva });
}

/** Мост к окну ✎ страницы: `rid` — номер отправки (повтор после обрыва не создаёт вторую версию). */
type RuchnayaMost = (p: Pick<DorabotkaRuchnaya, "komnata" | "name" | "ploshchad" | "drugie" | "kak_bylo"> & { rid: string }) => Promise<Postavleno>;

type Opcii = { api: Api; stranica: string; key: string; list: string; css: string; cap: HTMLElement; dva: HTMLElement };

export function sdelatSotnyu(o: Opcii): void {
  const { api, list, css } = o;
  const zagruzitPlan1 = zagruzitPlanVersii1(o.stranica, o.key);
  let sost: ListSostoyanie = { istoriya: [], tekushaya: 1, limit: null };
  let panel: HTMLElement | null = null;
  let rezhim: Rezhim = null;
  let chernovik: Chernovik & { rid?: string } = pustoj();
  let opros = 0;
  const osnovy = new Map<string, Promise<Osnova>>();

  const svoi = (): string[] => { try { return JSON.parse(localStorage.getItem(SVOI) ?? "[]") as string[]; } catch { return []; } };
  const zapomnit = (id: string): void => { try { localStorage.setItem(SVOI, JSON.stringify([...svoi(), id].slice(-100))); } catch { /* закрытое хранилище */ } };
  const aktivnyj = (): Zapis | null => {
    const z = sost.istoriya.at(-1);
    return z && !z.reshenie && z.status !== "cancelled" ? z : null;
  };
  const limitTekst = (): string | null => (sost.limit ? LIMIT_TEKST[sost.limit] : null);
  const foto = (): string | null => {
    const im = document.getElementById("pgImg") as HTMLImageElement | null;
    return im && im.naturalWidth > 0 && !o.dva.classList.contains("nosrc") ? im.src : null;
  };

  /** Рисунки и план показанной версии листа: 1 — из плана версии 1 (папка листов воркера), дальше — из итога той доработки, что её создала. */
  function osnova(v: number): Promise<Osnova> {
    const kluch = String(v);
    const bylo = osnovy.get(kluch);
    if (bylo) return bylo;
    const p = (async (): Promise<Osnova> => {
      if (v === 1) {
        const pv: PlanVersii | null = planVersiiIz(await zagruzitPlan1(list));
        return { urovni: narisovatPervuyu(pv, css).urovni, plan: pv!.plan };
      }
      const z = sost.istoriya.find((q) => q.versiya === v && q.reshenie === "ostavleno");
      const itog = z ? await api.itog(z.id) : null;
      const urovni = itog ? narisovat(itog, css) : [];
      if (!itog || !urovni.length) throw new Error(`нет версии ${v}`);
      return { urovni, plan: itog.plan };
    })();
    osnovy.set(kluch, p);
    p.catch(() => osnovy.delete(kluch));
    return p;
  }

  async function obnovit(): Promise<void> {
    const novoe = await api.list(list);
    if (novoe) sost = novoe;
    znachok();
  }

  // ── кнопки в шапке колонки «Планировка» ────────────────────────────────────────────────────────────────
  const bDorab = knopka("✎ Доработать", () => void otkryt(), { id: "dsotKn", class: "dsot-b" });
  const bIst = knopka("⟲", () => okoIstorii(!document.getElementById("dsotIst")), { id: "dsotIstKn", class: "dsot-b dsot-i", "aria-label": "История доработок", title: "История доработок" });
  o.cap.append(el("div", { class: "dsot-kn" }, bDorab, bIst));
  function znachok(): void {
    const z = aktivnyj();
    const s = !z ? "" : idyot(z.status) ? "zhdem" : z.status === "done" ? "srav" : "oshibka";
    bDorab.textContent = s === "zhdem" ? "⏳ Дорабатывается…" : s === "srav" ? "● Готово — посмотреть" : s === "oshibka" ? "! Не получилось" : "✎ Доработать";
    bDorab.dataset.s = s;
    bIst.hidden = !sost.istoriya.some((q) => q.reshenie === "ostavleno") && sost.tekushaya === 1;
  }

  // ── панель на месте колонок ─────────────────────────────────────────────────────────────────────────────
  function zanyat(): HTMLElement {
    if (panel) { panel.replaceChildren(); return panel; }
    panel = el("div", { id: "dsot" });
    o.dva.after(panel);
    o.dva.hidden = true;
    document.body.classList.add("d-sot");
    return panel;
  }
  function zakryt(): void {
    clearInterval(opros);
    opros = 0;
    panel?.remove();
    panel = null;
    rezhim = null;
    o.dva.hidden = false;
    document.body.classList.remove("d-sot");
  }
  const shapka = (zakryvat: () => void, ...eshche: HTMLElement[]): HTMLElement =>
    el("div", { class: "dr verh" }, ...eshche, knopka("✕", zakryvat, { class: "vpravo", "aria-label": "Закрыть доработку", title: "Закрыть" }));

  /** Что показать по запросу листа: ждём, сравниваем или сообщаем о сбое. Нет нерешённого запроса — выбор области. */
  async function otkryt(): Promise<void> {
    document.getElementById("dsotIst")?.remove();
    await obnovit();
    const z = aktivnyj();
    if (!z) return vybor();
    if (idyot(z.status)) return zhdem(z);
    if (z.status === "done") return sravnenie(z);
    return oshibka(z);
  }

  // ── выбор области ────────────────────────────────────────────────────────────────────────────────────────
  async function vybor(): Promise<void> {
    const baza = sost.tekushaya;
    const src = foto();
    if (!src) return vsplyvashka("Нет фото листа — доработать нельзя");
    let os: Osnova;
    try { os = await osnova(baza); } catch { return vsplyvashka("План листа не загрузился — попробуйте позже"); }
    if (chernovik.ramka && (chernovik as { baza?: number }).baza !== baza) Object.assign(chernovik, { ramka: null, ves: false });
    (chernovik as { baza?: number }).baza = baza;
    rezhim = "vybor";
    const box = zanyat();
    const c = chernovik;
    const u = os.urovni.find((x) => x.id === c.uroven) ?? os.urovni[0]!;
    c.uroven = u.id;
    const na: Vybor = { ramka: null, ves: false };           // зеркало рамки на фото листа
    const otpr = knopka("Отправить", () => void otpravit(c, u, baza), { class: "dgl" });
    const schet = el("small", { class: "schet" });
    const podsk = el("small", { class: "podskazka" });
    const bObl = knopka("Выделить область", () => { if (c.ves) c.ramka = null; c.ves = false; sPlan.risovat(); obnovit1(); });
    const bVes = knopka("Весь план",() => { Object.assign(c, vesPlan()); sPlan.risovat(); obnovit1(); });
    const obnovit1 = (): void => {
      bObl.setAttribute("aria-pressed", String(!c.ves));
      bVes.setAttribute("aria-pressed", String(c.ves));
      const ob = oblastSvg(c, u.svg);
      na.ves = c.ves;
      na.ramka = !ob ? null : ob === "ves_plan" ? { ...VES } : ramkaNaFoto(os.plan, ob as Exclude<Oblast, "ves_plan">, u.id);
      sFoto.risovat();
      otpr.disabled = !(c.ramka && tekstGodnyj(c.text)) || !!limitTekst();
      schet.textContent = schyotchik(c.text);
      podsk.textContent = c.text ? podskazkaTeksta(c.text) : "";
    };
    const sPlan = stsena(u.url, "Планировка", c, { pravit: true, izmeneno: obnovit1 });
    const sFoto = stsena(src, "Исходный лист", na);
    const pole = el("textarea", { id: "dsotChto", placeholder: "Что не так на этой области? Например: «здесь должна быть дверь»", "aria-label": "Что исправить", rows: 2, maxlength: CFG.tekst_max });
    pole.value = c.text;
    pole.oninput = () => { c.text = pole.value; obnovit1(); };
    pole.onkeydown = (e) => e.stopPropagation();             // стрелки двигают курсор, а не листы
    const para = el("div", { class: "para", "data-vid": "stalo" },
      el("div", { class: "pol bylo" }, el("span", {}, "Ваш лист"), sFoto),
      el("div", { class: "pol stalo pravit" }, el("span", {}, "Планировка — выделите область"), sPlan));
    const bF = knopka("Фото листа", () => pokaz("bylo"), { "aria-pressed": "false" });
    const bP = knopka("Планировка", () => pokaz("stalo"), { "aria-pressed": "true" });
    const pokaz = (k: string): void => { para.dataset.vid = k; bF.setAttribute("aria-pressed", String(k === "bylo")); bP.setAttribute("aria-pressed", String(k === "stalo")); sFoto.risovat(); sPlan.risovat(); };
    const etazhi = os.urovni.length > 1 ? el("div", { class: "dr etazhi", role: "group", "aria-label": "Какой план" },
      ...os.urovni.map((x) => knopka(x.name, () => { Object.assign(c, { uroven: x.id, ramka: null, ves: false }); void vybor(); }, { "aria-pressed": String(x.id === u.id) }))) : null;
    box.append(...[
      shapka(() => { zakryt(); }, bObl, bVes),
      etazhi,
      el("div", { class: "perekl", role: "group", "aria-label": "Фото или план" }, bF, bP),
      para,
      limitTekst() ? el("div", { class: "limit", role: "status" }, limitTekst()!) : null,
      el("div", { class: "dniz" }, pole, otpr),
      el("div", { class: "dr podpis" }, schet, podsk),
    ].filter((x): x is HTMLElement => !!x));
    obnovit1();
  }

  async function otpravit(c: Chernovik & { rid?: string }, u: Uroven, baza: number): Promise<void> {
    const ob = oblastSvg(c, u.svg);
    if (!ob || !tekstGodnyj(c.text)) return;
    c.rid ??= crypto.randomUUID();                           // повтор после обрыва связи не создаёт второй запрос
    rezhim = "zhdem";
    ozhidanie(null);
    const r = await api.postavit({ list, baza, uroven: /^[A-Za-z0-9_.-]{1,40}$/.test(u.id) ? u.id : null, oblast: ob, tekst: c.text.trim(), request_id: c.rid });
    if (r.ok) {
      zapomnit(r.id);
      chernovik = pustoj();
      return otkryt();
    }
    if (r.error === "stale") {                               // пока выделяли, лист поменяли из другой вкладки: текст остаётся, рамку — заново
      delete c.rid;
      Object.assign(c, { ramka: null, ves: false });
      await obnovit();
      vsplyvashka("Лист изменился — выделите область заново");
      return vybor();
    }
    if (r.error === "limit_hour" || r.error === "limit_day" || r.error === "busy") {
      delete c.rid;
      await obnovit();
      if (r.error !== "busy") sost.limit = r.error;
      return r.error === "busy" ? otkryt() : vybor();
    }
    rezhim = "oshibka";
    const box = zanyat();
    ekranOshibka(box, { tekst: c.text, ves: c.ves, eshche: () => void otpravit(c, u, baza), zakryt: () => { zakryt(); } });
  }

  // ── ожидание ────────────────────────────────────────────────────────────────────────────────────────────
  function ozhidanie(z: Zapis | null): void {
    const box = zanyat();
    const svoj = !z || svoi().includes(z.id);
    box.append(
      shapka(() => { zakryt(); startOprosa(); }),
      el("div", { class: "zhdem", role: "status" }, el("i"),
        el("span", {}, "Нейросеть дорабатывает план…"),
        el("small", {}, "обычно 5–10 минут; можно закрыть окно — запрос не пропадёт, на кнопке появится «Готово»"),
        z && svoj ? knopka("Отменить запрос", () => void otmenitZapros(z)) : null));
  }
  function zhdem(z: Zapis): void {
    rezhim = "zhdem";
    ozhidanie(z);
    startOprosa();
  }
  async function otmenitZapros(z: Zapis): Promise<void> {
    if (!(await api.reshit(z.id, "otmenit"))) { vsplyvashka("Не получилось отменить — попробуйте ещё раз"); return; }
    await obnovit();
    zakryt();
  }
  /** Раз в 5 с спрашиваем сервер, пока запрос идёт; закончился — открытая панель сама переходит к итогу, закрытая — кнопка меняет вид. */
  function startOprosa(): void {
    clearInterval(opros);
    const z0 = aktivnyj();
    if (!z0 || !idyot(z0.status)) return;
    opros = window.setInterval(() => void (async () => {
      await obnovit();
      const z = aktivnyj();
      if (z && idyot(z.status)) return;
      clearInterval(opros);
      opros = 0;
      if (panel && rezhim === "zhdem") await otkryt();
    })(), 5000);
  }

  function oshibka(z: Zapis): void {
    rezhim = "oshibka";
    const box = zanyat();
    ekranOshibka(box, {
      tekst: z.tekst, ves: z.oblast === "ves_plan", prichina: prichinaOtkaza(z.prichina),
      eshche: () => void (async () => { Object.assign(chernovik, { text: z.tekst, uroven: z.uroven, ramka: null, ves: false }); await api.reshit(z.id, "otmenit"); await obnovit(); await vybor(); })(),
      zakryt: () => void (async () => { await api.reshit(z.id, "otmenit"); await obnovit(); zakryt(); })(),
    });
  }

  // ── итог: «Было — ваш лист | Стало» ─────────────────────────────────────────────────────────────────────
  async function sravnenie(z: Zapis): Promise<void> {
    const src = foto();
    const itog = await api.itog(z.id);
    const stalo = itog ? narisovat(itog, css) : [];
    if (!itog || !stalo.length || !src) { vsplyvashka("Итог не загрузился — попробуйте ещё раз"); return; }
    const bylo = itog.bylo ? narisovat(itog.bylo, css) : (await osnova(z.baza).catch(() => null))?.urovni ?? [];
    if (!bylo.length) { vsplyvashka("Итог не загрузился — попробуйте ещё раз"); return; }
    rezhim = "srav";
    const box = zanyat();
    const reshit = async (delo: "ostavit" | "otmenit", eshche = false): Promise<void> => {
      box.querySelectorAll("button").forEach((b) => { b.disabled = true; });
      const ok = await api.reshit(z.id, delo, eshche);
      if (!ok) { vsplyvashka("Не получилось сохранить решение — попробуйте ещё раз"); await otkryt(); return; }
      if (delo === "ostavit" && !eshche) { box.replaceChildren(el("div", { class: "zhdem", role: "status" }, el("i"), el("span", {}, "План обновляется…"))); obnovitStranicu(); return; }
      await obnovit();
      if (eshche) { osnovy.clear(); return vybor(); }
      zakryt();
    };
    ekranSravnenieFoto({
      box, alt: `Лист ${list}`, foto: src, naFoto: ramkaNaFoto(itog.bylo?.plan ?? itog.plan, z.oblast, z.uroven),
      bylo, stalo, oblast: z.oblast, uroven: z.uroven, izmeneniya: itog.izmeneniya, zametka: limitTekst(), planStalo: itog.plan, planBylo: itog.bylo?.plan,
      ostavit: () => void reshit("ostavit"), otmenit: () => void reshit("otmenit"), eshche: () => void reshit("ostavit", true),
    });
  }

  // ── история ⟲ ───────────────────────────────────────────────────────────────────────────────────────────
  function okoIstorii(pokazat: boolean): void {
    document.getElementById("dsotIst")?.remove();
    if (!pokazat) return;
    const vernut = (v: number): void => void (async () => {
      const net = await api.vernut(list, v);
      if (net) { vsplyvashka(net === "busy" ? "Сначала решите по доработке этого листа" : "Не получилось вернуть версию — попробуйте ещё раз"); return; }
      obnovitStranicu();
    })();
    const stroka = (shapkaStr: string, tekst: string, v: number | null) => el("li", {},
      el("div", {}, el("small", {}, shapkaStr), tekst),
      v ? (v === sost.tekushaya ? el("em", {}, "сейчас") : knopka("Вернуть эту", () => vernut(v))) : null);
    const stroki = sost.istoriya.slice().reverse().flatMap((z) => z.reshenie === "ostavleno" && z.versiya
      ? [stroka([`Версия ${z.versiya}`, kogda(z.createdAt)].join(" · "), `«${z.tekst}»`, z.versiya)] : []);
    document.body.append(el("div", { class: "dsot-ist", id: "dsotIst", role: "dialog", "aria-label": "История доработок" },
      el("header", {}, el("strong", {}, `Сейчас версия ${sost.tekushaya}`), knopka("✕", () => okoIstorii(false), { "aria-label": "Закрыть историю" })),
      el("ul", {}, ...stroki, stroka("Версия 1", "как прочла нейросеть", 1))));
  }

  // ── ручная правка названия и площади: окно ✎ страницы (index.html, `areaEdit`) шлёт её сюда; с ключом она идёт новой версией листа на сервер ──
  // Страница после успеха перезагружается сама — как после «Оставить»: данные листа тогда берутся из тура показанной версии с ручными правками (`?tur=1`).
  // Основа — версия, с которой страница ЗАГРУЖЕНА (её запомнила ранняя подмена данных в шапке — window.__etazhiVersiya; нет — версия при запуске), а не свежая:
  // вкладка, открытая до чужой правки, получает от сервера «устарело» и не затирает чужое (замечание советника, ответ 73, P2).
  let zagruzhena: number | null = null;
  (window as unknown as { __etazhiRuchnaya?: RuchnayaMost }).__etazhiRuchnaya = async ({ rid, ...pravka }) => {
    const baza = (window as unknown as { __etazhiVersiya?: number }).__etazhiVersiya ?? zagruzhena ?? sost.tekushaya;
    return api.ruchnaya({ list, baza, request_id: rid, ...pravka });
  };

  // ── запуск ──────────────────────────────────────────────────────────────────────────────────────────────
  void (async () => {
    await obnovit();
    zagruzhena = sost.tekushaya;
    const z = aktivnyj();
    if (z && idyot(z.status)) startOprosa();
  })();
}
