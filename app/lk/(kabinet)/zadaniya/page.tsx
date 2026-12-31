import { PlansView } from "@/components/lk/PlansView";
import { permsOfPartner, requireLkPerm } from "@/lib/lk/menu-access";

export const metadata = { title: "Задания · RemLab ЛК" };

export default async function PlansPage({ searchParams }: { searchParams: Promise<{ lang?: string }> }) {
  const { lang } = await searchParams;
  const partner = await requireLkPerm(["plans.view.all", "plans.view.own"], { readStopped: true, lang });
  return <PlansView perms={permsOfPartner(partner)} />;
}
