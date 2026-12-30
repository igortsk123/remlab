import { SsylkaCardView } from "@/components/usage/SsylkaCardView";

export const metadata = { title: "Ссылка покупателя · RemLab ЛК" };

// Карточка ссылки: свойства и числа — сотруднику Админа; хронология визитов — только владельцу (режет ручка).
export default async function SsylkaPage({ params }: { params: Promise<{ id: string }> }) {
  return <SsylkaCardView id={(await params).id} />;
}
