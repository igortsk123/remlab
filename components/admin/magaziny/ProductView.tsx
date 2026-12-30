"use client";

// Карточка товара «как в интернет-магазине»: фото и 3D слева, справа название, цена, метки, артикул и ссылки; ниже вкладки
// «Характеристики · Путь в 3D · Стили · Наличие». Зачем: по одному товару понять, почему он (не) в 3D, и открыть его в магазине или модель.

import { useState, type ReactNode } from "react";
import Script from "next/script";
import { Button } from "@/components/base/buttons/button";
import { ButtonGroup, ButtonGroupItem } from "@/components/base/button-group/button-group";
import { Tabs, TabList, TabPanel } from "@/components/application/tabs/tabs";
import { LinkExternal01 } from "@untitledui/icons";
import { cx } from "@/utils/cx";
import { fmtDateTime, fmtDay } from "@/lib/admin/dates";
import { ExternalButton, Failed, Loading, PageHead, Pill, StageMark, StageRow, TABS_44, useLoad } from "@/components/admin/magaziny/bits";
import { Thumb } from "@/components/admin/magaziny/ProductsList";
import { isNotFound, realApi, type Api } from "@/components/admin/magaziny/api";
import { NAL_COLOR, NAL_LABEL, SOST_COLOR, SOST_LABEL, STAGES, STIL_LABEL, dash, noteOf, rub, safeUrl, shopHref } from "@/components/admin/magaziny/model";
import { ProverkaPanel } from "@/components/admin/magaziny/ProverkaPanel";
import { itogOf, statusOf, type Rol } from "@/components/admin/magaziny/proverka";
import type { MagaziniOtvet, Stil, TovarKarta, TovarKartaOtvet } from "@/contracts/magaziny";

const CATALOG: Record<TovarKarta["status_kataloga"], { label: string; color: "success" | "warning" | "gray" }> = {
  active: { label: "активен", color: "success" }, missing: { label: "пропал из фида", color: "warning" }, archived: { label: "в архиве", color: "gray" },
};
const OSNOVANIE: Record<TovarKarta["nalichie_svedeniya"]["osnovanie"], string> = { kartochka: "карточке", fid: "фиду", net: "нет данных" };

/** Строка «название — значение» (образец — «Настройки» iOS; правило «Д»): свойства списком, а не плитками. */
function Line({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex min-h-14 items-center justify-between gap-4 border-b border-secondary px-5 last:border-b-0">
      <span className="text-sm text-tertiary">{label}</span>
      <span className="text-right text-sm font-semibold text-primary">{children}</span>
    </div>
  );
}
const Panel = ({ children }: { children: ReactNode }) => <div className="overflow-hidden rounded-2xl border border-secondary bg-primary shadow-xs">{children}</div>;

export function ExtraLines({ t }: { t: TovarKarta }) {
  return (
    <div data-testid="harakteristiki-vse">
      <Line label="Этап в ведомости">{t.etap == null ? "нет данных" : `${t.etap} из 10`}</Line>
      <Line label="Код ведомости"><span className="break-all font-mono text-xs">{t.kod ?? "нет данных"}</span></Line>
    </div>
  );
}

/** «Показать все» (макет n59 v4, блок 10): сначала главное, по кнопке — служебные строки ведомости конвейера; ни одна не выдумана — нет значения, «нет данных». */
export function Characteristics({ t }: { t: TovarKarta }) {
  const c = CATALOG[t.status_kataloga];
  const [all, setAll] = useState(false);
  return (
    <Panel>
      <Line label="Тип">{dash(t.tip)}</Line>
      <Line label="Габариты, см">{t.gabarity ? `${t.gabarity.w} × ${t.gabarity.d} × ${t.gabarity.h}` : "нет данных"}</Line>
      <Line label="Главный стиль">{t.stil ? (STIL_LABEL[t.stil] ?? t.stil) : "не оценён"}</Line>
      <Line label="Фид">{t.fid_domain}</Line>
      <Line label="В каталоге"><Pill color={c.color}>{c.label}</Pill></Line>
      {all && <ExtraLines t={t} />}
      <div className="flex justify-center border-t border-secondary">
        <button type="button" aria-expanded={all} onClick={() => setAll((v) => !v)} className="min-h-11 px-5 text-sm font-semibold text-brand-secondary">
          {all ? "Свернуть" : "Показать все"}
        </button>
      </div>
    </Panel>
  );
}

/** Подпись пройденной стадии, если конвейер своей не дал (макет n59 v4: «активен, в наличии», «фото живое», габариты, «главный: …», «допущена»); только для ✓ и только из того, что есть в карточке. */
export function stageNote(t: TovarKarta, i: number): string | null {
  const s = t.put3d[i];
  if (!s) return null;
  if (s.tekst) return s.tekst;
  if (s.status !== "ok") return null;
  switch (STAGES[i]) {
    case "Выбор": return `${CATALOG[t.status_kataloga].label}${t.nalichie === "есть" ? ", в наличии" : ""}`;
    case "Загрузка": return "фото живое";
    case "Габариты": return t.gabarity ? `${t.gabarity.w} × ${t.gabarity.d} × ${t.gabarity.h}` : null;
    case "Стили": return t.stil ? `главный: ${STIL_LABEL[t.stil] ?? t.stil}` : null;
    default: return "допущена";
  }
}

/** Пять стадий. Все пройдены — пять строк с подписями (макет, блок 11). Есть непройденная — пройденные подряд (две и больше) сворачиваем в одну строку «Выбор · Загрузка · …»,
 *  непройденная — отдельно, с причинами и «в этапе: …» справа (блоки 12 и 13); сверху — ряд из пяти значков. */
export function PathPanel({ t }: { t: TovarKarta }) {
  const allOk = t.put3d.every((s) => s.status === "ok");
  type Row = { kind: "one"; i: number } | { kind: "run"; from: number; to: number };
  const rows: Row[] = [];
  for (let i = 0; i < t.put3d.length; ) {
    let j = i;
    while (!allOk && t.put3d[j]?.status === "ok") j += 1;
    if (j - i >= 2) { rows.push({ kind: "run", from: i, to: j }); i = j; } else { rows.push({ kind: "one", i }); i += 1; }
  }
  return (
    <Panel>
      <div className="flex items-center justify-between gap-3 border-b border-secondary px-5 py-4">
        <span className="text-sm font-semibold text-primary">Путь в 3D</span>
        <StageRow stages={t.put3d} />
      </div>
      {rows.map((r) => {
        if (r.kind === "run") {
          return (
            <div key={`run${r.from}`} className="flex items-center gap-3 border-b border-secondary px-5 py-4 last:border-b-0">
              <StageMark status="ok" size="lg" />
              <span className="text-sm font-semibold text-primary">{STAGES.slice(r.from, r.to).join(" · ")}</span>
            </div>
          );
        }
        const s = t.put3d[r.i]!;
        const name = STAGES[r.i]!;
        const note = stageNote(t, r.i);
        const stuck = s.status === "zhdet" || s.status === "net";
        return (
          <div key={name} className="flex flex-col gap-1.5 border-b border-secondary px-5 py-4 last:border-b-0 sm:flex-row sm:items-start sm:justify-between sm:gap-4">
            <div className="flex min-w-0 items-start gap-3">
              <StageMark status={s.status} label={name} size="lg" />
              <div className="flex min-w-0 flex-col gap-1.5">
                <span className="text-sm font-semibold text-primary">{name === "Модель" && s.status === "net" ? "Модель не допущена" : name}</span>
                {note && <span className="text-xs text-tertiary">{note}</span>}
                {name === "Модель" && t.prichiny.length > 0 && (
                  <span className="flex flex-wrap gap-1.5">{t.prichiny.map((p) => <Pill key={p.kod} color={t.sostoyanie === "model_est" ? "gray" : "error"}>{p.fraza}</Pill>)}</span>
                )}
              </div>
            </div>
            {stuck && <span className="pl-9 text-xs text-tertiary sm:pl-0 sm:text-right">{`в этапе: ${t.vozrast_v_etape_dnej == null ? "нет данных" : `${t.vozrast_v_etape_dnej} дн. · по последней проверке`}`}</span>}
          </div>
        );
      })}
    </Panel>
  );
}

/** Шесть стилей: балл 0–10 и «✓ прошёл» по порогу. Нет балла — «нет данных» (не выдуманное число); не оценён целиком — «не оценён». */
export function StylesPanel({ t }: { t: TovarKarta }) {
  // stili = null — товар «ждёт оценки» (≈2 480 активных): порог и шесть строк остаются, в каждой «нет данных». Порог 6,6 — наш единый из кода, владелец его не утверждал (a5 §9): подпись «наш порог».
  const stili = t.stili ?? { porog: 6.6, ocenen_kogda: null, ocenki: (Object.keys(STIL_LABEL) as Stil[]).map((s) => ({ stil: s, ocenka: null, proshel: null })) };
  const { porog, ocenki, ocenen_kogda } = stili;
  return (
    <Panel>
      <div className="flex items-center justify-between px-5 pt-4 text-xs text-tertiary">
        <span>{ocenen_kogda ? `оценено ${fmtDay(ocenen_kogda)} · сырой балл` : t.stili ? "сырой балл" : "оценок пока нет"}</span><span>наш порог {String(porog).replace(".", ",")}</span>
      </div>
      <div className="mx-5 mt-3 flex items-center justify-between gap-4 rounded-xl bg-secondary px-4 py-3" data-testid="glavnyj-stil">
        <span className="text-sm text-tertiary">Главный стиль</span>
        <span className="text-right text-sm font-semibold text-primary">{t.stil ? (STIL_LABEL[t.stil] ?? t.stil) : "не оценён"}</span>
      </div>
      <ul className="flex flex-col gap-1 px-5 pb-4 pt-2">
        {ocenki.map((o) => (
          <li key={o.stil} className="grid grid-cols-[6.5rem_1fr_4.5rem] items-center gap-3 py-2 sm:grid-cols-[8rem_1fr_4.5rem_5rem]">
            <span className="text-sm text-secondary">{STIL_LABEL[o.stil] ?? o.stil}</span>
            <span className="relative h-2 rounded-full bg-secondary_alt" role="img" aria-label={o.ocenka === null ? "нет данных" : `оценка ${o.ocenka}`}>
              {o.ocenka !== null && <span className={cx("absolute inset-y-0 left-0 rounded-full", o.proshel ? "bg-brand-solid" : "bg-utility-neutral-500")} style={{ width: `${Math.min(100, o.ocenka * 10)}%` }} />}
              <span aria-hidden className="absolute -inset-y-1 w-px bg-border-primary" style={{ left: `${porog * 10}%` }} />
            </span>
            <span className="text-right text-sm font-semibold tabular-nums text-primary">{o.ocenka === null ? "нет данных" : String(o.ocenka).replace(".", ",")}</span>
            <span className="hidden text-xs text-tertiary sm:block">{o.ocenka === null ? "" : o.proshel ? "✓ прошёл" : "нет"}</span>
          </li>
        ))}
      </ul>
    </Panel>
  );
}

export function AvailabilityPanel({ t }: { t: TovarKarta }) {
  const n = t.nalichie_svedeniya;
  return (
    <Panel>
      <Line label="Наличие"><Pill color={NAL_COLOR[t.nalichie]}>{NAL_LABEL[t.nalichie]}</Pill></Line>
      <Line label="По">{OSNOVANIE[n.osnovanie]}</Line>
      <Line label="Проверено">{n.provereno_kogda ? fmtDateTime(n.provereno_kogda) : "—"}</Line>
      <Line label="Фид видел">{n.fid_videl_kogda ? fmtDay(n.fid_videl_kogda) : "—"}</Line>
    </Panel>
  );
}

/** Слева — фото и 3D. 3D открывается по кнопке: тяжёлую модель сразу не грузим. */
export function Gallery({ t }: { t: TovarKarta }) {
  const [mode, setMode] = useState<"foto" | "3d">("foto");
  const model = t.ssylka_3d;
  return (
    <div className="flex flex-col gap-3">
      <div className="relative flex aspect-[4/3] w-full items-center justify-center overflow-hidden rounded-xl bg-secondary">
        <ButtonGroup aria-label="Фото или 3D" size="md" className="absolute left-3 top-3 z-1" selectionMode="single" disallowEmptySelection selectedKeys={[mode]}
          onSelectionChange={(k) => { const v = [...k][0]; if (v === "foto" || (v === "3d" && model)) setMode(v); }}>
          <ButtonGroupItem id="foto" className="min-h-11 px-4 md:min-h-0">Фото</ButtonGroupItem>
          <ButtonGroupItem id="3d" isDisabled={!model} className="min-h-11 px-4 md:min-h-0">3D</ButtonGroupItem>
        </ButtonGroup>
        {mode === "3d" && model ? (
          <>
            <Script src="/vendor/model-viewer.min.js" type="module" strategy="afterInteractive" />
            <model-viewer src={model} alt={t.nazvanie} camera-controls="" auto-rotate="" shadow-intensity="1" style={{ width: "100%", height: "100%" }} />
          </>
        ) : (
          <Thumb src={t.preview} alt={t.nazvanie} size="fill" className="rounded-none bg-transparent" />
        )}
      </div>
      {/* полоса миниатюр под окном (макет n59 v4): фото всегда, 3D — если модель есть; те же два режима, что у переключателя, цель нажатия ≥ 44 px */}
      <div className="flex gap-2" data-testid="miniatyury">
        <button type="button" aria-label="Показать фото" aria-pressed={mode === "foto"} onClick={() => setMode("foto")}
          className={cx("size-14 overflow-hidden rounded-lg border-2 bg-secondary", mode === "foto" ? "border-brand" : "border-transparent")}>
          <Thumb src={t.preview} alt="" size="fill" className="rounded-none bg-transparent" />
        </button>
        {model && (
          <button type="button" aria-label="Показать 3D" aria-pressed={mode === "3d"} onClick={() => setMode("3d")}
            className={cx("flex size-14 items-center justify-center rounded-lg border-2 bg-secondary text-sm font-semibold text-secondary", mode === "3d" ? "border-brand" : "border-transparent")}>
            3D
          </button>
        )}
      </div>
      {!model && <p className="text-xs text-tertiary" data-testid="net-modeli">3D: модели нет</p>}
    </div>
  );
}

export function ProductPage({ shopMid, domain, t, rol = "sotrudnik", api = realApi }: { shopMid: number; domain: string; t: TovarKarta; rol?: Rol; api?: Api }) {
  const shop = safeUrl(t.ssylka_sait);
  const note = noteOf(t);
  const model = t.ssylka_3d;
  const [tab, setTab] = useState("char");
  return (
    <div className="flex flex-col gap-6">
      <PageHead back={domain} backHref={shopHref(shopMid)} title={t.nazvanie} />
      <section className="card grid gap-6 p-5 md:grid-cols-2">
        <Gallery t={t} />
        <div className="flex min-w-0 flex-col gap-4">
          <p className="text-display-sm font-semibold text-primary">{rub(t.cena)}</p>
          <div className="flex flex-wrap items-center gap-2">
            <Pill color={NAL_COLOR[t.nalichie]}>{t.nalichie === "нет" ? "Нет в наличии" : NAL_LABEL[t.nalichie]}</Pill>
            <Pill color={SOST_COLOR[t.sostoyanie]}>{SOST_LABEL[t.sostoyanie]}</Pill>
            {note && t.sostoyanie !== "model_est" && <Pill color="error">{note}</Pill>}
          </div>
          {note && t.sostoyanie === "model_est" && <p className="flex items-center gap-2 rounded-xl bg-secondary px-4 py-3 text-sm text-secondary"><span aria-hidden className="size-2 shrink-0 rounded-full bg-utility-neutral-500" /><span><strong className="font-semibold text-primary">Замечание:</strong> {note}</span></p>}
          {t.zamechaniya.filter((z) => z !== note).length > 0 && <div className="flex flex-wrap items-center gap-1.5" data-testid="ogrehi"><span className="text-sm text-tertiary">Замечания:</span>{t.zamechaniya.filter((z) => z !== note).map((z) => <Pill key={z} color="gray">{z}</Pill>)}</div>}
          {t.sostoyanie === "model_est" && <ProverkaPanel key={t.id} mid={shopMid} id={t.id} status={statusOf(t)} itog={itogOf(t)} gk={t.gk} prichina={t.proverka?.brak_comment ?? null} rol={rol} api={api} />}
          <div className="flex items-center justify-between rounded-xl border border-secondary px-4 py-3"><span className="text-sm text-tertiary">Артикул</span><span className="text-sm font-semibold text-primary">{dash(t.artikul)}</span></div>
          <div className="flex flex-col gap-3 sm:flex-row sm:flex-wrap [&>*]:min-h-11 [&>*]:sm:min-h-0">
            {shop && <ExternalButton href={shop} color="primary">В магазине</ExternalButton>}
            {model && <Button href={model} target="_blank" rel="noopener noreferrer" size="md" color="secondary" iconTrailing={LinkExternal01}>3D-модель</Button>}
          </div>
        </div>
      </section>
      <Tabs selectedKey={tab} onSelectionChange={(k) => setTab(String(k))}>
        <TabList type="underline" size="md" aria-label="Разделы товара" items={[{ id: "char", label: "Характеристики" }, { id: "path", label: "Путь в 3D" }, { id: "style", label: "Стили" }, { id: "avail", label: "Наличие" }]} className={`overflow-x-auto ${TABS_44}`} />
        <TabPanel id="char" className="pt-4"><Characteristics t={t} /></TabPanel>
        <TabPanel id="path" className="pt-4"><PathPanel t={t} /></TabPanel>
        <TabPanel id="style" className="pt-4"><StylesPanel t={t} /></TabPanel>
        <TabPanel id="avail" className="pt-4"><AvailabilityPanel t={t} /></TabPanel>
      </Tabs>
    </div>
  );
}

/** Ошибка ручки · загрузка · «Товара нет» (404) · иначе карточка. Без своего состояния — отдельно проверяется тестом. */
export function ProductBody({ mid, data, failed, onRetry, rol, api }: { mid: number; data: { shops: MagaziniOtvet; card: TovarKartaOtvet | null } | null; failed: boolean; onRetry: () => void; rol?: Rol; api?: Api }) {
  const back = <PageHead back="Магазины" backHref="/admin/magaziny" title="Товар" />;
  if (failed && !data) return <div className="flex flex-col gap-6">{back}<Failed what="товар" onRetry={onRetry} /></div>;
  if (!data) return <div className="flex flex-col gap-6">{back}<Loading label="Загружаем товар…" /></div>;
  const shop = data.shops.magaziny.find((m) => m.id === mid);
  if (!data.card) return <div className="flex flex-col gap-6"><PageHead back={shop?.domain ?? "Магазины"} backHref={shop ? shopHref(mid) : "/admin/magaziny"} title="Товар" /><div className="card"><p className="text-md font-semibold text-primary">Товара нет</p><p className="mt-1 text-sm text-tertiary">Такого артикула нет в снимке магазина — возможно, ссылка устарела.</p></div></div>;
  return <ProductPage shopMid={mid} domain={shop?.domain ?? "Магазин"} t={data.card.tovar} rol={rol} api={api} />;
}

export function ProductView({ mid, id, api = realApi, rol = "sotrudnik" }: { mid: number; id: string; api?: Api; rol?: Rol }) {
  const { data, failed, reload } = useLoad(async () => ({
    shops: await api.magaziny(),
    card: await api.tovar(mid, id).catch((e: unknown) => { if (isNotFound(e)) return null; throw e; }),
  }), [api, mid, id]);
  return <ProductBody mid={mid} data={data} failed={failed} onRetry={reload} rol={rol} api={api} />;
}
