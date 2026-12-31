import { requireLkPerm } from "@/lib/lk/menu-access";
import { KeysView } from "@/components/lk/KeysView";

export const metadata = { title: "Подключение сайта · RemLab ЛК" };

export default async function KeysPage({ searchParams }: { searchParams: Promise<{ lang?: string }> }) {
  const { lang } = await searchParams;
  await requireLkPerm(["keys.company"], { lang });
  return <KeysView />;
}
