// «Доработать» на странице этажей (план etazhi-dorabotka-01, Ф3; T-20261208-34; макет v2 — T-27, принят советником, ответ 287).
// Скрипт подключается к листалке и оборачивает её функции. Всё состояние — на сервере (ручки `/api/etazhi/dorabotka`):
// перезагрузка и другие вкладки его не теряют. Нет ключа `?o=` или ручки отвечают не так (выключено) — страница как была.

import { sdelatApi } from "@/lib/etazhi/stranica/api";
import { sdelatDeystviya, type Deystviya } from "@/lib/etazhi/stranica/deystviya";
import { byId, el } from "@/lib/etazhi/stranica/dom";
import { sdelatEkran } from "@/lib/etazhi/stranica/ekran";
import { istoriya, zakrytIstoriyu } from "@/lib/etazhi/stranica/ekrany";
import { obernut, otkrytList, pokazatSnova, tekushij, zagruzheno } from "@/lib/etazhi/stranica/listalka";
import { sdelatOkno } from "@/lib/etazhi/stranica/okno";
import { zapustitOpros } from "@/lib/etazhi/stranica/opros";
import { sdelatPolosu } from "@/lib/etazhi/stranica/polosa";
import { sdelatSostoyanie } from "@/lib/etazhi/stranica/sostoyanie";
import { slushatKlaviaturu } from "@/lib/etazhi/stranica/vybor";

export async function zapustit(css: string, stili: string): Promise<void> {
  const key = new URLSearchParams(location.search).get("o");
  const stranica = location.pathname.replace(/index\.html$/, "").split("/").filter(Boolean).pop();
  if (!key || !stranica) return;
  const api = sdelatApi(stranica, key);
  const listy = await api.stranica();
  if (!listy) return;                                         // выключено — кнопки нет
  document.head.append(el("style", {}, stili));

  const s = sdelatSostoyanie(api, css, listy);
  const pozzhe: { d?: Deystviya } = {};                     // кнопки и экраны ссылаются на действия, а те — на них
  const polosa = sdelatPolosu(s, { dorabotat: () => void pozzhe.d!.nachat(), istoriya: () => otkrytIstoriyu(!document.getElementById("ist")) });
  const okno = sdelatOkno();
  const ekran = sdelatEkran(s, okno, polosa, () => pozzhe.d!);
  let peririsovat = (): void => {};

  /** Свежее состояние листа с сервера: версия, запрос, лимит. */
  async function obnovit(name: string): Promise<void> {
    const novoe = await api.list(name);
    if (!novoe) return;
    s.sost.set(name, novoe);
    const z = novoe.istoriya.at(-1);
    if (z) s.svodka.set(name, { list: name, id: z.id, status: z.status, reshenie: z.reshenie, tekushaya: novoe.tekushaya });
    if ((await s.primenit(name, novoe.tekushaya)) && tekushij().name === name && !okno.rezhim) peririsovat();
    if (tekushij().name === name) ekran(); else polosa.znachki();
  }
  pozzhe.d = sdelatDeystviya(s, okno, polosa, { ekran, obnovit });

  function otkrytIstoriyu(da: boolean): void {
    zakrytIstoriyu();
    const name = tekushij().name, z = s.sost.get(name);
    if (da && z) istoriya({ zapisi: z.istoriya, tekushaya: z.tekushaya, vernut: (v) => void (async () => {
      await api.vernut(name, v);
      await obnovit(name);
      if (tekushij().name === name) otkrytIstoriyu(true);
    })() });
  }

  let zaprosheno = "";
  peririsovat = obernut({
    mozhnoListat: () => okno.rezhim !== "vybor",             // пока выделяют область, палец — рамке
    priSmene: zakrytIstoriyu,
    walk3d: (name) => s.pokazano.get(name)?.walk3d ?? null,
    posleLista: () => {
      ekran();
      const name = tekushij().name;
      if (name !== zaprosheno) { zaprosheno = name; void obnovit(name); }
    },
  });
  byId("v3d").addEventListener("click", zakrytIstoriyu);
  slushatKlaviaturu();
  zapustitOpros(s, {
    obnovit, znachki: polosa.znachki,
    otkryt: (i, j) => { okno.otkryt(null); zakrytIstoriyu(); otkrytList(i, j); },
  });
  if (zagruzheno()) pokazatSnova();                           // листы уже загружены; нет — листалка покажет сама, уже с крюками
}
