import { requireActivePartner } from "@/lib/lk/auth";
import { CompanyView } from "@/components/lk/CompanyView";

export const metadata = { title: "Компания · RemLab ЛК" };

export default async function CompanyPage() {
  await requireActivePartner();   // остановленному — только «Задания» и «Отчёт» (Z134)
  return <CompanyView />;
}
