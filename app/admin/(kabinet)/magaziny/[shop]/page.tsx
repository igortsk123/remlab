import { Suspense } from "react";
import { headers } from "next/headers";
import { notFound } from "next/navigation";
import { ShopView } from "@/components/admin/magaziny/ShopView";
import { rolOfCookie } from "@/components/admin/magaziny/rol";
import { isOwnerRequest } from "@/lib/admin/owner";

export const metadata = { title: "Магазин · RemLab ЛК" };

// `?tab=fidy` — вкладка «Фиды»; `?fid=<id>` — список товаров сразу по одному фиду (ссылка «Товары фида»).
// «Скачать список (CSV)» — кнопку видит только владелец (роль по входу, как у кнопок отметки). Сама ручка CSV закрыта входом администратора (решение a11/a14, замечание a8 MINOR 1): по прямой ссылке выгрузка открыта любому админу — это не защита, а скрытая кнопка.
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
