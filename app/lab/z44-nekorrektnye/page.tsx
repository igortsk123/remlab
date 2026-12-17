import Link from "next/link";
import { MeshAuditLogin } from "@/components/lab/MeshAuditLogin";
import { reviewerOk } from "@/lib/mesh-review/auth";
import { dorabotkaShow, readPlanText } from "@/lib/trial/nekorrektnye-files";
import {
  londonStamp, planSvgs, ramkaText, sostoyanieRu, versiiCards, type NekorrektnaRecord, type VersiyaCard,
} from "@/lib/trial/nekorrektnye-view";
import { spisok } from "@/lib/trial/repo-nekorrektna";
import { Razobrano } from "./Razobrano";
import s from "./z44.module.css";

export const metadata = { title: "Некорректные планировки", robots: { index: false, follow: false } };
export const dynamic = "force-dynamic";

const PAGE = 200;
const PAGES_MAX = 5;   // до 1000 случаев на странице; больше — лог всё равно хранит, а разбор идёт с новых
type Filter = "novye" | "razobrany" | "vse";
const FILTERS: { key: Filter; label: string }[] = [{ key: "novye", label: "Новые" }, { key: "razobrany", label: "Разобранные" }, { key: "vse", label: "Все" }];

const href = (f: Filter, id?: string): string => `/lab/z44-nekorrektnye?f=${f}${id ? `&id=${encodeURIComponent(id)}` : ""}`;
const ts = (v: string): number => new Date(v).getTime();

async function vseSluchai(): Promise<NekorrektnaRecord[]> {
  const out: NekorrektnaRecord[] = [];
  for (let i = 0; i < PAGES_MAX; i++) {
    const part = await spisok({ limit: PAGE, cursor: out.at(-1)?.id });
    out.push(...part);
    if (part.length < PAGE) break;
  }
  return out;
}

// Разбор случаев «Планировка некорректна» (Z44 К14, владелец TG 6687): у человека обе правки рамкой использованы и ни одна версия не годится.
// Доступ — как у /lab/mesh-audit (кука владельца, без индексации). Данные — `lib/trial/repo-nekorrektna.ts` (К13).
export default async function Z44NekorrektnyePage({ searchParams }: { searchParams: Promise<{ f?: string; id?: string }> }) {
  if (!(await reviewerOk())) {
    return <main className="mx-auto max-w-5xl px-4"><MeshAuditLogin title="Некорректные планировки — вход" /></main>;
  }
  const sp = await searchParams;
  const all = (await vseSluchai()).slice().sort((a, b) => ts(b.created_at) - ts(a.created_at));
  const nomerOf = new Map(all.map((r, i) => [r.id, all.length - i] as const));   // № = порядок поступления, 1 — самый ранний
  const novyh = all.filter((r) => r.status === "novaya").length;
  const razobrano = all.length - novyh;
  const filter: Filter = FILTERS.find((x) => x.key === sp.f)?.key ?? (novyh > 0 || all.length === 0 ? "novye" : "vse");
  const list = all.filter((r) => (filter === "novye" ? r.status === "novaya" : filter === "razobrany" ? r.status === "razobrana" : true));
  const idx = Math.max(0, list.findIndex((r) => r.id === sp.id));
  const rec = list[idx];

  return (
    <div className={s.root}>
      <header className={s.head}>
        <h1 className={s.title}>Некорректные планировки</h1>
        <p className={s.count} data-testid="z44-schetchik">новых {novyh} / разобрано {razobrano}</p>
        <nav className={s.filters} aria-label="Фильтр">
          {FILTERS.map((x) => (
            <Link key={x.key} href={href(x.key)} className={x.key === filter ? s.fOn : s.fOff} aria-current={x.key === filter ? "page" : undefined}>{x.label}</Link>
          ))}
        </nav>
      </header>
      {rec ? <Sluchay rec={rec} nomer={nomerOf.get(rec.id) ?? 0} /> : (
        <p className={s.pusto} data-testid="z44-pusto">{filter === "novye" ? "Новых случаев нет — страница пополнится сама, когда человек нажмёт «Планировка некорректна»." : "Здесь пока пусто."}</p>
      )}
      <footer className={s.niz}>
        <Link className={s.arrow} aria-label="Предыдущий случай" aria-disabled={idx <= 0} href={idx > 0 ? href(filter, list[idx - 1]?.id) : href(filter, rec?.id)} data-testid="z44-nazad">‹</Link>
        <div className={s.nom} aria-live="polite" data-testid="z44-nom">{rec ? `случай ${idx + 1} из ${list.length}` : "случай — из —"}<small>{rec ? `№ ${nomerOf.get(rec.id)}` : ""}</small></div>
        <Link className={s.arrow} aria-label="Следующий случай" aria-disabled={!rec || idx >= list.length - 1} href={rec && idx < list.length - 1 ? href(filter, list[idx + 1]?.id) : href(filter, rec?.id)} data-testid="z44-vpered">›</Link>
      </footer>
    </div>
  );
}

async function Sluchay({ rec, nomer }: { rec: NekorrektnaRecord; nomer: number }) {
  const cards = versiiCards(rec);
  const plans = await Promise.all(cards.map(async (c) => (c.plan_path ? planSvgs(await readPlanText(rec.job_id, c.plan_path), c.ramki, c.podpis) : null)));
  const dor = await Promise.all(rec.snimok.dorabotki.slice().sort((a, b) => a.nomer - b.nomer).map((d) => dorabotkaShow(rec.job_id, d)));
  return (
    <main className={s.sluchay} data-testid="z44-sluchay" data-status={rec.status}>
      <div className={s.sluchayHead}>
        <h2 className={s.nomer}>№ {nomer} <span className={rec.status === "novaya" ? s.bNew : s.bDone}>{rec.status === "novaya" ? "новый" : "разобран"}</span></h2>
        <p className={s.meta}>{londonStamp(rec.created_at)} · задание <code>{rec.job_id}</code></p>
      </div>
      <div className={s.body}>
        <figure className={s.foto}>
          {rec.snimok.foto.path ? (
            // eslint-disable-next-line @next/next/no-img-element -- служебная страница, лист отдаёт своя закрытая ручка
            <img src={`/api/lab/z44-nekorrektnye/${encodeURIComponent(rec.id)}/foto`} alt="Лист-фото планировки" data-testid="z44-foto" />
          ) : <div className={s.zaglushka} data-testid="z44-foto-net">листа-фото на томе уже нет</div>}
          <figcaption>Лист</figcaption>
        </figure>
        <div className={s.versii}>
          {cards.map((c, i) => <Versiya key={c.nomer} c={c} plan={plans[i] ?? null} />)}
        </div>
      </div>
      <section className={s.zhurnal} aria-label="Журнал правок">
        <h3>Журнал правок</h3>
        {dor.length === 0 && <p className={s.mut}>Правок в записи нет.</p>}
        {dor.map((d) => (
          <article key={d.nomer} className={s.pravka} data-testid={`z44-pravka-${d.nomer}`}>
            <h4>Правка {d.nomer} <span className={s.mut}>· {sostoyanieRu(d.sostoyanie)}{d.resultVersion ? ` · версия ${d.resultVersion}` : ""}</span></h4>
            <p><b>Рамки:</b> {d.ramki.length ? d.ramki.map(ramkaText).join("; ") : "нет данных"}</p>
            {d.zhurnalNet ? <p className={s.mut}>Журнала правки на этом томе нет.</p> : d.zhurnal && (
              <>
                <p><b>Ответ системы:</b> {d.zhurnal.itog ?? "—"}{d.zhurnal.izmeneno !== null ? ` · изменено элементов: ${d.zhurnal.izmeneno}` : ""}</p>
                {d.zhurnal.prichina && <p><b>Причина отказа:</b> {d.zhurnal.prichina}</p>}
                {d.zhurnal.stroki.length > 0 && <details><summary>Отчёт слияния ({d.zhurnal.stroki.length})</summary><ul>{d.zhurnal.stroki.map((x, i) => <li key={i}>{x}</li>)}</ul></details>}
              </>
            )}
          </article>
        ))}
      </section>
      <Razobrano id={rec.id} status={rec.status} note={rec.note} razobranaAt={rec.razobrana_at ? londonStamp(rec.razobrana_at) : null} />
    </main>
  );
}

function Versiya({ c, plan }: { c: VersiyaCard; plan: ReturnType<typeof planSvgs> | null }) {
  return (
    <figure className={`${s.versiya} ${c.derzhal ? s.derzhal : ""}`} data-testid={`z44-versiya-${c.nomer}`}>
      <figcaption>
        <b>{c.podpis}</b>
        {c.derzhal && <span className={s.bHeld} data-testid="z44-derzhal">человек держал эту версию в момент «Да»</span>}
      </figcaption>
      {!c.plan_path ? (
        <div className={s.zaglushka} data-testid="z44-zaglushka">правка не дала результата</div>
      ) : !plan ? (
        <div className={s.zaglushka} data-testid="z44-ne-chitaetsya">план этой версии не читается</div>
      ) : (
        <div className={s.plan}>
          {plan.map((p) => <div key={p.level} data-testid="z44-plan" dangerouslySetInnerHTML={{ __html: p.svg }} />)}
          {c.izZhurnala && <p className={s.mut} data-testid="z44-iz-zhurnala">байтов версии на томе уже нет — план взят из журнала правки</p>}
          {c.ramki.length > 0 && <p className={s.mut}>Рамки правки: {c.ramki.map((r) => `№${r.n}`).join(", ")}</p>}
        </div>
      )}
    </figure>
  );
}
