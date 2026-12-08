// «Доработать»: что делает человек — выделить и отправить, отменить, повторить, решить («оставить / отменить / ещё»).

import type { Zapis } from "@/lib/etazhi/stranica/api";
import { etazh, vChernovik } from "@/lib/etazhi/stranica/chernovik";
import { byId } from "@/lib/etazhi/stranica/dom";
import { vsplyvashka, zakrytIstoriyu } from "@/lib/etazhi/stranica/ekrany";
import { oblastIz } from "@/lib/etazhi/stranica/geom";
import { tekushij, v2d } from "@/lib/etazhi/stranica/listalka";
import type { Okno } from "@/lib/etazhi/stranica/okno";
import type { Polosa } from "@/lib/etazhi/stranica/polosa";
import type { Otpravka, Sostoyanie } from "@/lib/etazhi/stranica/sostoyanie";
import { ekranVybor, pustoj } from "@/lib/etazhi/stranica/vybor";

type Svyaz = { ekran: () => void; obnovit: (name: string) => Promise<void> };

export function sdelatDeystviya(s: Sostoyanie, okno: Okno, polosa: Polosa, { ekran, obnovit }: Svyaz) {
  async function nachat(): Promise<void> {
    const name = tekushij().name;
    zakrytIstoriyu();
    v2d();
    const baza = s.sost.get(name)?.tekushaya ?? 1;
    const e = await etazh(s, name, baza, null);
    if (!e || tekushij().name !== name || s.aktivnyj(name)) return;
    const c: Otpravka = s.chernoviki.get(name) ?? pustoj();
    if (c.baza !== undefined && c.baza !== baza) Object.assign(c, { ramka: null, ves: false });   // рамка была на другой версии
    c.baza = baza;
    s.chernoviki.set(name, c);
    okno.otkryt("vybor");
    ekranVybor({
      box: okno.box, alt: `План ${name}`, foto: tekushij().sheet, urovni: e.urovni, c, zametka: s.limitTekst(name),
      otpravit: () => void otpravit(name, c), zakryt: () => { s.chernoviki.delete(name); okno.otkryt(null); polosa.knopki(); },
    });
  }

  async function otpravit(name: string, c: Otpravka): Promise<void> {
    if (s.shlyom.has(name) || !c.ramka) return;
    s.shlyom.set(name, c);
    s.neUshlo.delete(name);
    ekran();
    const baza = c.baza ?? s.sost.get(name)?.tekushaya ?? 1;   // та версия, на которой выделяли, а не та, что успела смениться
    const e = await etazh(s, name, baza, c.uroven);
    c.rid ??= crypto.randomUUID();                            // повтор после обрыва связи не создаёт второй запрос
    const r = e ? await s.api.postavit({
      list: name, baza, uroven: /^[A-Za-z0-9_.-]{1,40}$/.test(e.u.id) ? e.u.id : null, oblast: oblastIz(c.ramka, e.vb, c.ves),
      tekst: c.text.trim(), request_id: c.rid,
    }) : { ok: false as const, error: "set" };
    s.shlyom.delete(name);
    if (!r.ok && r.error === "stale") return zanovo(name, c);
    const limit = !r.ok && (r.error === "limit_hour" || r.error === "limit_day") ? r.error : null;
    if (r.ok) {
      s.zapomnit(r.id);
      s.chernoviki.delete(name);
      s.svodka.set(name, { list: name, id: r.id, status: "queued", reshenie: null, tekushaya: baza });
    } else if (limit || r.error === "busy") {
      delete c.rid;
      s.chernoviki.set(name, c);
    } else s.neUshlo.set(name, c);
    await obnovit(name);
    const z = s.sost.get(name);
    if (limit && z) z.limit = limit;
    if (tekushij().name === name) ekran(); else polosa.znachki();
  }

  /** Пока выделяли, лист поменяли из другой вкладки: текст остаётся, рамку — заново по новой версии. */
  async function zanovo(name: string, c: Otpravka): Promise<void> {
    delete c.rid;
    s.chernoviki.set(name, Object.assign(c, { ramka: null, ves: false }));
    okno.otkryt(null);
    await obnovit(name);
    vsplyvashka("Лист изменился — выделите область заново");
    if (tekushij().name === name) await nachat();
  }

  async function otmenit(name: string, z: Zapis): Promise<void> {
    if (!(await s.api.reshit(z.id, "otmenit"))) return obnovit(name);
    await vChernovik(s, name, z);
    await obnovit(name);
    if (tekushij().name === name) await nachat();              // рамка и текст на месте — поправить и отправить снова
  }

  async function eshcheRaz(name: string, z: Zapis): Promise<void> {
    const c = await vChernovik(s, name, z);
    if (!c || !(await s.api.reshit(z.id, "otmenit"))) return obnovit(name);
    await obnovit(name);
    await otpravit(name, c);
  }

  async function zakrytOshibku(name: string, z: Zapis): Promise<void> {
    await vChernovik(s, name, z);
    await s.api.reshit(z.id, "otmenit");
    await obnovit(name);
  }

  async function reshit(name: string, z: Zapis, delo: "ostavit" | "otmenit", eshche = false): Promise<void> {
    okno.box.querySelectorAll("button").forEach((b) => { b.disabled = true; });
    const ok = await s.api.reshit(z.id, delo, eshche);
    if (ok && delo === "ostavit") { okno.otkryt(null); byId("v3d").textContent = "3D обновляется…"; }
    await obnovit(name);
    byId("v3d").textContent = "3D";
    if (!ok) { okno.kluch = ""; vsplyvashka("Не получилось сохранить решение — попробуйте ещё раз"); ekran(); }
    else if (eshche && tekushij().name === name) await nachat();
  }

  return { nachat, otpravit, otmenit, eshcheRaz, zakrytOshibku, reshit };
}

export type Deystviya = ReturnType<typeof sdelatDeystviya>;
