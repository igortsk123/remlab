import { OtchetView } from "@/components/lk/OtchetView";
import { requireLkPerm } from "@/lib/lk/menu-access";

export const metadata = { title: "Отчёт для акта · RemLab ЛК" };

export default async function OtchetPage({ searchParams }: { searchParams: Promise<{ lang?: string }> }) {
  const { lang } = await searchParams;
  await requireLkPerm(["finance.view"], { readStopped: true, lang });
  return <OtchetView />;
}
