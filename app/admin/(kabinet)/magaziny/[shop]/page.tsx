import { Suspense } from "react";
import { notFound } from "next/navigation";
import { ShopView } from "@/components/admin/magaziny/ShopView";

export const metadata = { title: "Магазин · RemLab ЛК" };

// `?tab=fidy` — вкладка «Фиды»; `?fid=<id>` — список товаров сразу по одному фиду (ссылка «Товары фида»).
export default async function ShopPage({ params }: { params: Promise<{ shop: string }> }) {
  const { shop } = await params;
  if (!/^\d{1,9}$/.test(shop)) notFound();
  return (
    <Suspense>
      <ShopView mid={Number(shop)} />
    </Suspense>
  );
}
