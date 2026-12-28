import { requireLkPerm } from "@/lib/lk/menu-access";
import { CompanyView } from "@/components/lk/CompanyView";

export const metadata = { title: "Компания · RemLab ЛК" };

export default async function CompanyPage() {
  await requireLkPerm(["company.manage", "staff.manage"]);
  return <CompanyView />;
}
