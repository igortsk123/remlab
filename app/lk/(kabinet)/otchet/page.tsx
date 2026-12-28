import { OtchetView } from "@/components/lk/OtchetView";
import { requireLkPerm } from "@/lib/lk/menu-access";

export const metadata = { title: "Отчёт по офисам и ключам · RemLab ЛК" };

export default async function OtchetPage() {
  await requireLkPerm(["finance.view"], { readStopped: true });
  return <OtchetView />;
}
