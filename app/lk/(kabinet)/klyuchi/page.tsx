import { requireLkPerm } from "@/lib/lk/menu-access";
import { KeysView } from "@/components/lk/KeysView";

export const metadata = { title: "Подключение сайта · RemLab ЛК" };

export default async function KeysPage() {
  await requireLkPerm(["keys.company"]);
  return <KeysView />;
}
