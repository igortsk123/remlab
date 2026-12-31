import { requireLkPerm } from "@/lib/lk/menu-access";
import { IstoriyaView } from "@/components/lk/IstoriyaView";

export const metadata = { title: "История · RemLab ЛК" };

export default async function IstoriyaPage({ searchParams }: { searchParams: Promise<{ lang?: string }> }) {
  const { lang } = await searchParams;
  await requireLkPerm(["finance.view"], { readStopped: true, lang });   // Р2: остановленная компания читает историю
  return <IstoriyaView />;
}
