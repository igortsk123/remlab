// «Доработать» на листе сотни (T-20261210-p-dorabotka; слово владельца TG 4529, совет 262, п.2.5 и 3(д)):
// «Было — ваш лист» (ФОТО листа) | «Стало — план после правки» (вектор), а под «Стало» переключатель «Стало | Прежний план»:
// фото с вектором не сравнить, а правку вектора человек должен видеть. Подсветка и число «вне рамки» — только из списка изменённого с сервера
// (как в `sravnenie.ts`, который здесь не правится; этот экран — его двойник для сотни).

import type { Izmenenie, Itog, Oblast } from "@/lib/etazhi/stranica/api";
import { el, knopka } from "@/lib/etazhi/stranica/dom";
import { podsvetitSotnyu, strokaIzmenenij } from "@/lib/etazhi/stranica/dorabotka-otmetki";
import { dolyaIz, kolca, union, VES, viewBoxOf, vRamke, type Dolya } from "@/lib/etazhi/stranica/geom";
import { svgUrl, type Uroven } from "@/lib/etazhi/stranica/risunok";
import { stsena, type Stsena } from "@/lib/etazhi/stranica/stsena";

export type OpciiFoto = {
  box: HTMLElement; alt: string;
  /** Фото листа — адрес картинки (`img/<лист>-list.jpg`). */
  foto: string;
  /** Рамка на фото (`ramkaNaFoto`); null — привязать нельзя, на фото рамки нет (для «Весь план» рамка на всю картинку). */
  naFoto: Dolya | null;
  bylo: Uroven[]; stalo: Uroven[]; oblast: Oblast; uroven: string | null; izmeneniya: Itog["izmeneniya"];
  zametka: string | null; ostavit: () => void; otmenit: () => void; eshche: () => void;
  /** Планы «стало» и «было» — для строки «что изменилось» (названия комнат у изменённого). */
  planStalo?: unknown; planBylo?: unknown;
  /** Для теста: подмена `stsena`. */
  sdelat?: typeof stsena;
};

export function ekranSravnenieFoto(o: OpciiFoto, vybran: string | null = o.uroven, vid: "stalo" | "staryj" = "stalo", mignut = false): void {
  const sdelat = o.sdelat ?? stsena;
  const novyj = o.stalo.find((u) => u.id === vybran) ?? o.stalo[0]!;
  const staryj = o.bylo.find((u) => u.id === novyj.id) ?? o.bylo[0]!;
  const spisok: Izmenenie[] = o.izmeneniya ?? [];
  const nichego = spisok.length === 0;
  const vb = union(viewBoxOf(staryj.svg)!, viewBoxOf(novyj.svg)!);
  const ves = o.oblast === "ves_plan";
  const zdes = !o.uroven || novyj.id === o.uroven;
  const ramkaPlana = zdes || ves ? dolyaIz(o.oblast, vb) : null;
  const ramkaFoto = ves ? { ...VES } : o.naFoto;

  const sFoto: Stsena = sdelat(o.foto, `${o.alt}: ваш лист`, { ramka: ramkaFoto, ves });
  const sStalo: Stsena = sdelat(svgUrl(podsvetitSotnyu(vRamke(novyj.svg, vb), spisok, novyj.id)), `${o.alt}: стало`, { ramka: ramkaPlana, ves }, { kolca: kolca(spisok, novyj.id, vb) });
  const sStaryj: Stsena = sdelat(svgUrl(vRamke(staryj.svg, vb)), `${o.alt}: прежний план`, { ramka: ramkaPlana, ves });
  sStalo.hidden = vid !== "stalo";
  sStaryj.hidden = vid !== "staryj";
  const podpis = el("span", {}, vid === "stalo" ? "Стало — план после правки" : "Прежний план");
  const bylo = el("div", { class: "pol bylo" }, el("span", {}, "Было — ваш лист"), sFoto);
  const stalo = el("div", { class: "pol stalo" }, podpis, sStalo, sStaryj);
  const para = el("div", { class: "para", "data-vid": "stalo" }, bylo, stalo);

  // телефон (один столбец): «Было | Стало» — как на этажах; прежний план — отдельным переключателем под правой колонкой
  const bB = knopka("Было", () => pokaz("bylo"), { "aria-pressed": "false" });
  const bS = knopka("Стало", () => pokaz("stalo"), { "aria-pressed": "true" });
  const pokaz = (k: string) => { para.dataset.vid = k; bB.setAttribute("aria-pressed", String(k === "bylo")); bS.setAttribute("aria-pressed", String(k === "stalo")); };
  const kS = knopka("Стало", () => perekl("stalo"), { "aria-pressed": String(vid === "stalo") });
  const kP = knopka("Прежний план", () => perekl("staryj"), { "aria-pressed": String(vid === "staryj") });
  const perekl = (k: "stalo" | "staryj") => {
    sStalo.hidden = k !== "stalo";
    sStaryj.hidden = k !== "staryj";
    podpis.textContent = k === "stalo" ? "Стало — план после правки" : "Прежний план";
    kS.setAttribute("aria-pressed", String(k === "stalo"));
    kP.setAttribute("aria-pressed", String(k === "staryj"));
    (k === "stalo" ? sStalo : sStaryj).risovat?.();
  };

  const vne = spisok.filter((i) => !i.v_ramke);
  const mig = () => {
    perekl("stalo");
    pokaz("stalo");
    sStalo.querySelectorAll<HTMLElement>(".kolco").forEach((k) => { k.hidden = true; void k.offsetWidth; k.hidden = false; });
  };
  const pokazatVne = () => {
    if (vne.some((i) => i.uroven === novyj.id)) return mig();
    o.box.replaceChildren();                                  // изменённое — на другом этаже: открыть его и обвести
    ekranSravnenieFoto(o, vne[0]!.uroven, "stalo", true);
  };
  o.box.append(...[
    o.stalo.length > 1 ? el("div", { class: "dr etazhi", role: "group", "aria-label": "Какой план" },
      ...o.stalo.map((x) => knopka(x.name, () => { o.box.replaceChildren(); ekranSravnenieFoto(o, x.id, vid); }, { "aria-pressed": String(x.id === novyj.id) }))) : null,
    el("div", { class: "perekl", role: "group", "aria-label": "Было или стало" }, bB, bS),
    para,
    // ничего не изменилось: сравнивать нечего и «оставлять» нечего — только «Доработать ещё» и «Закрыть»
    nichego ? null : el("div", { class: "dr etazhi", role: "group", "aria-label": "Стало или прежний план" }, kS, kP),
    el("p", { class: "izm-stroka", role: "status" }, strokaIzmenenij(spisok, o.planStalo, o.planBylo)),
    vne.length ? knopka(`Изменено вне рамки: ${vne.length} · показать`, pokazatVne, { class: "vne" }) : null,
    el("div", { class: "dr srav-kn" },
      ...(nichego ? [] : [knopka("Оставить", o.ostavit, { class: "dgl" }), knopka("Отменить", o.otmenit)]),
      knopka("Доработать ещё", o.eshche, { disabled: !!o.zametka, title: o.zametka }),
      ...(nichego ? [knopka("Закрыть", o.otmenit)] : [])),
    o.zametka ? el("div", { class: "limit" }, o.zametka) : null,
  ].filter((x): x is HTMLDivElement | HTMLButtonElement => !!x));
  if (mignut) requestAnimationFrame(mig);
}
