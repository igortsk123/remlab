import { notFound } from "next/navigation";
import { ProductView } from "@/components/admin/magaziny/ProductView";

export const metadata = { title: "Товар · RemLab ЛК" };

export default async function ProductPage({ params }: { params: Promise<{ shop: string; id: string }> }) {
  const { shop, id } = await params;
  if (!/^\d{1,9}$/.test(shop) || !id) notFound();
  return <ProductView mid={Number(shop)} id={decodeURIComponent(id)} rol="vladelec" />;
}
