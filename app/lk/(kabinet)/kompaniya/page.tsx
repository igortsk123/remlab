import { requireLkPerm } from "@/lib/lk/menu-access";
import { CompanyView } from "@/components/lk/CompanyView";

export const metadata = { title: "Компания · RemLab ЛК" };

export default async function CompanyPage({ searchParams }: { searchParams: Promise<{ lang?: string }> }) {
  const { lang } = await searchParams;
  await requireLkPerm(["company.manage", "staff.manage"], { lang });
  return <CompanyView />;
}
