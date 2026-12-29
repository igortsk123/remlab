import { headers } from "next/headers";
import { notFound } from "next/navigation";
import { ProductView } from "@/components/admin/magaziny/ProductView";
import { rolOfCookie } from "@/components/admin/magaziny/rol";
import { isOwnerRequest } from "@/lib/admin/owner";

export const metadata = { title: "Товар · RemLab ЛК" };

export default async function ProductPage({ params }: { params: Promise<{ shop: string; id: string }> }) {
  const { shop, id } = await params;
  if (!/^\d{1,9}$/.test(shop) || !id) notFound();
  // кнопки отметки — только владельцу (тот же допуск, что у ручки отметки); сотруднику — плашка без кнопок
  const rol = rolOfCookie((await headers()).get("cookie"), (req) => isOwnerRequest(req));
  return <ProductView mid={Number(shop)} id={decodeURIComponent(id)} rol={rol} />;
}
