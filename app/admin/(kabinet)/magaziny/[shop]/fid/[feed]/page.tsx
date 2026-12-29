import { notFound } from "next/navigation";
import { FeedView } from "@/components/admin/magaziny/FeedView";

export const metadata = { title: "Фид · RemLab ЛК" };

export default async function FeedPage({ params }: { params: Promise<{ shop: string; feed: string }> }) {
  const { shop, feed } = await params;
  if (!/^\d{1,9}$/.test(shop) || !feed) notFound();
  return <FeedView mid={Number(shop)} feedId={decodeURIComponent(feed)} />;
}
