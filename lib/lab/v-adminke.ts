// Z177-q24 (владелец TG 1169/1170: «меню на этих страницах»): страницы конвейера `/lab/mesh-audit`, `/lab/mesh-check`, `/lab/cutout-check` рисуются ВНУТРИ рамки
// «Админ» (меню слева, группа «Каталог»; на телефоне — закреплённая шапка и полоса «Каталог»), когда их открыл вошедший администратор на тест-сайте с
// `LAB_OPEN_FOR_ADMIN=1`. Вход по ключу проверяющего (без админа), прод, без входа — прежний вид без меню. Одно условие на всё: рамка (`components/lab/LabRamka.tsx`)
// и доступ (`lib/mesh-review/auth.ts: reviewerOk`) спрашивают ЭТУ функцию, своё `&&` нигде не повторяют.
import { isAdminSession } from "@/lib/admin/auth";
import { labOpenForAdmin } from "@/lib/lab/otkryt-adminu";

export async function labVAdminke(): Promise<boolean> {
  return labOpenForAdmin() && (await isAdminSession());
}
