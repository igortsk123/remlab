import Script from "next/script";
import { MeshAuditBatchBar } from "@/components/lab/MeshAuditBatchBar";
import { MeshAuditLogin } from "@/components/lab/MeshAuditLogin";
import { MeshAuditSeen } from "@/components/lab/MeshAuditSeen";
import { MeshCheckBoard } from "@/components/lab/MeshCheckBoard";
import { MeshCheckReviewer } from "@/components/lab/MeshCheckReviewer";
import { reviewerOk } from "@/lib/mesh-review/auth";
import { batchState, servedSkus } from "@/lib/mesh-audit/repo-batches";
import { listSection, sectionCounts, seenCount, type CheckFilter } from "@/lib/mesh-audit/repo-check";
import { toView } from "@/lib/mesh-audit/repo-items";
import { batchCount, batchOfPage, clampPage, PAGE_SIZE, pageCount, pagesOfBatch } from "@/lib/mesh-audit/rules";
import { ALL_SECTION, firstOpenSection, validSection } from "@/lib/mesh-audit/sections";

export const metadata = {
  title: "Проверка мешей",
  robots: { index: false, follow: false },
};
export const dynamic = "force-dynamic";

const FILTERS: readonly CheckFilter[] = ["all", "todo", "bad"];

// Проверка мешей глазами (T-20261112-118, владелец TG 1361): фото товара и модель, «ок» / «брак», комментарий; разделы по типу товара.
// Z177-q32 (владелец TG 1226 «одну да»): здесь же бывшая «Приёмка мешей» — раздел «Все товары» (сплошной список по номеру #N, ссылки /lab/mesh-audit?page=N
// ведут сюда), плашка партии 3D, «просмотрено X из N»; «Переделать» = «✕ Брак». Данные — read-model, отметки — mesh_audit_marks/notes.
export default async function MeshCheckPage({ searchParams }: { searchParams: Promise<{ s?: string; f?: string; p?: string }> }) {
  if (!(await reviewerOk())) {
    return (
      <main className="mx-auto max-w-5xl px-4">
        <MeshAuditLogin />
      </main>
    );
  }
  const sp = await searchParams;
  const counts = await sectionCounts();
  const section = validSection(sp.s, counts) ?? firstOpenSection(counts) ?? "divan";
  const filter: CheckFilter = FILTERS.find((f) => f === sp.f) ?? "all";
  const head = await listSection(section, filter, 1);
  const pages = pageCount(head.total);
  const page = clampPage(sp.p, pages);
  const { items } = page === 1 ? head : await listSection(section, filter, page);
  const views = items.map(toView);
  // «покрутить 3D» — только где модель реально лежит на сервере (залитая партия), как на /lab/mesh-audit
  const batch = await batchState();
  const served = await servedSkus(batch);
  const all = section === ALL_SECTION;
  const total = counts.reduce((a, c) => a + c.total, 0);
  const thisBatch = batchOfPage(page);
  const modelUrls = Object.fromEntries(
    views.map((v) => {
      // старые партии без списка sku — по номеру страницы, как было на «Приёмке»: только в сплошном списке без фильтра, где номер страницы = номер у партии
      const token = served.bySku.get(v.sku) ?? (all && filter === "all" ? served.legacy.get(thisBatch) : undefined);
      return [v.id, token ? `/test/mesh-audit/releases/${token}/${v.modelPath}` : null];
    }),
  );

  const seen = await seenCount();
  const withModel = views.filter((v) => modelUrls[v.id]).length;
  const batchBar =
    all && filter === "all" ? (
      <MeshAuditBatchBar
        thisBatch={thisBatch}
        totalBatches={batchCount(total)}
        pages={pagesOfBatch(thisBatch)}
        initial={batch}
        servedOnPage={withModel}
        cardsOnPage={views.length}
      />
    ) : (
      <p className="text-xs text-tertiary" data-testid="mesh-batch-hint">
        3D у {withModel} из {views.length} карточек на странице. Загрузить партии 3D на сервер — в разделе «Все товары».
      </p>
    );

  return (
    <MeshCheckReviewer>
      <Script src="/vendor/model-viewer.min.js" type="module" strategy="afterInteractive" />
      <MeshCheckBoard
        key={`${section}:${filter}:${page}`}
        items={views}
        counts={counts}
        section={section}
        filter={filter}
        page={page}
        pages={pages}
        modelUrls={modelUrls}
        firstRank={(page - 1) * PAGE_SIZE + 1}
        seen={seen}
        seenTotal={total}
        batchBar={batchBar}
      />
      <MeshAuditSeen itemIds={views.map((v) => v.id)} />
    </MeshCheckReviewer>
  );
}
