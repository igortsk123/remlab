import { Suspense } from "react";
import { headers } from "next/headers";
import { notFound } from "next/navigation";
import { ShopView } from "@/components/admin/magaziny/ShopView";
import { rolOfCookie } from "@/components/admin/magaziny/rol";
import { isOwnerRequest } from "@/lib/admin/owner";

export const metadata = { title: "Магазин · RemLab ЛК" };

// `?tab=fidy` — вкладка «Фиды»; `?fid=<id>` — список товаров сразу по одному фиду (ссылка «Товары фида»).
// «Скачать список (CSV)» — только владельцу (ручка CSV другим отвечает 404): роль по входу, как у кнопок отметки.
export default async function ShopPage({ params }: { params: Promise<{ shop: string }> }) {
  const { shop } = await params;
  if (!/^\d{1,9}$/.test(shop)) notFound();
  const rol = rolOfCookie((await headers()).get("cookie"), (req) => isOwnerRequest(req));
  return (
    <Suspense>
      <ShopView mid={Number(shop)} csv={rol === "vladelec"} />
    </Suspense>
  );
}
