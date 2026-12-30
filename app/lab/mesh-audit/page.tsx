import { redirect } from "next/navigation";
import { auditToCheckHref } from "@/lib/mesh-audit/check-href";

export const dynamic = "force-dynamic";

// Z177-q32 (владелец TG 1226 «одну да»): «Приёмка мешей» и «Проверка мешей» — одна страница /lab/mesh-check. Старая ссылка /lab/mesh-audit?page=N
// ведёт на раздел «Все товары», страница N: закладки и ссылки не ломаются. Вход и показ — на новой странице (то же вход по ключу или админ).
export default async function MeshAuditPage({ searchParams }: { searchParams: Promise<{ page?: string }> }) {
  const { page } = await searchParams;
  redirect(auditToCheckHref(page));
}
