// Пропсы каркаса «Админ» (`components/lk/Shell.tsx`, area="admin") — одно место на обе рамки: кабинет `app/admin/(kabinet)/layout.tsx`
// и страницы конвейера `/lab/*` внутри Админа (`components/lab/LabRamka.tsx`, Z177-q24). Только строки и флаги: иконки через границу сервер/браузер не идут.
import { lkApiProverkaOn } from "@/lib/lk/api-proverka-on";
import { labOpenForAdmin } from "@/lib/lab/otkryt-adminu";

export const ADMIN_ACCOUNT = { name: "Владелец", hint: "вход по ключу владельца" };
export const ADMIN_EXIT = "/admin/exit";

export const adminRamka = () => ({ account: ADMIN_ACCOUNT, exitAction: ADMIN_EXIT, apiProverka: lkApiProverkaOn(), labOpen: labOpenForAdmin() });
