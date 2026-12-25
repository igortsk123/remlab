import { redirect } from "next/navigation";
import { partnerSession } from "@/lib/lk/auth";

export const dynamic = "force-dynamic";

export default async function LkIndex(): Promise<never> {
  redirect((await partnerSession(true)) ? "/lk/limit" : "/lk/vhod");
}
