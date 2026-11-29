import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { OwnerCheck } from "@/components/trial/OwnerCheck";
import { TryShell } from "@/components/trial/TryShell";
import c from "@/components/trial/check.module.css";
import { validId } from "@/lib/trial/http";
import { ownerKeyMatches } from "@/lib/trial/owner-key";
import { okEditKey } from "@/lib/trial/owner-check";

// Страница проверки владельца (T-try-etazhi-1, ADR-0498): только по ссылке с ключом владельца `?o=` (`owner-key.ts`); без верного ключа — 404, как «нет такой».
// Ключ правки `?k=` (по желанию) нужен лишь для картинки листа и ссылки в тур. noindex и no-referrer — как у остальных страниц пробы.
type Search = Promise<{ o?: string | string[]; k?: string | string[]; lang?: string | string[] }>;
const one = (v: string | string[] | undefined): string | null => (Array.isArray(v) ? v[0] : v) ?? null;

export const metadata: Metadata = { title: "Проверка пробы", robots: { index: false, follow: false }, referrer: "no-referrer" };
export const dynamic = "force-dynamic";

export default async function CheckPage({ params, searchParams }: { params: Promise<{ id: string }>; searchParams: Search }) {
  const { id } = await params;
  const sp = await searchParams;
  const o = one(sp.o);
  if (!validId(id) || !ownerKeyMatches(o) || !o) notFound();
  const k = one(sp.k);
  const kk = okEditKey(k) ? k : null;
  // язык: пометки комнат (`tekst_en`) и рамка страницы; переключатель держит ключи — без `?o=` страница 404 (до 29.11 «English» вёл на 404)
  const lang = one(sp.lang) === "en" ? "en" : "ru";
  return (
    <TryShell lang={lang} explicit path={`/try/${encodeURIComponent(id)}/check?o=${o}${kk ? `&k=${kk}` : ""}`}>
      <div className={c.page}>
        <OwnerCheck id={id} o={o} k={kk} lang={lang} />
      </div>
    </TryShell>
  );
}
