import { requireLkPerm } from "@/lib/lk/menu-access";
import { LimitView } from "@/components/lk/LimitView";

export const metadata = { title: "Лимит · RemLab ЛК" };

export default async function LimitPage({ searchParams }: { searchParams: Promise<{ lang?: string }> }) {
  const { lang } = await searchParams;
  const p = await requireLkPerm(["finance.view"], { readStopped: true, lang });   // Р2: остановленная компания читает остаток
  return <LimitView readOnly={p.stopped} />;
}
