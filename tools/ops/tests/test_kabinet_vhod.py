"""Z120 · страж входа кабинета партнёра и «Админ» — к открытию `/lk*`, `/admin*`, `/api/lk/*`, `/api/admin/*` в `caddy/Caddyfile.rem-lab` (директор 25.12 ❓1).

Caddy пускает эти пути на основное имя целиком, поэтому «без входа — отказ, а не страница» держит ТОЛЬКО приложение. Здесь (без сборки и базы) проверяется код:
  · каждая ручка `app/api/admin/**/route.ts` и `app/api/lk/**/route.ts` в КАЖДОМ своём методе проверяет вход раньше, чем что-либо читает или пишет
    (`isAdminRequest` / `isAdmin` — «Админ», `partnerOfRequest` / `gate` — кабинет); до проверки допустимы только разбор адреса и тела и частота;
  · публичны по устройству только: вход по телефону (`/api/lk/login`, `/login/verify`), вебхук бота кабинета (секрет в заголовке), вход владельца
    по телефону (`/admin/enter`: код в бот или постоянный код, без ключа), выходы (только стирают cookie) — список ниже; новая публичная ручка — только строкой сюда с причиной;
  · страницы `/admin/**` — под каркасом с `requireAdmin()` (без входа 404), страницы кабинета — под каркасом с `requirePartner()` (→ /lk/vhod;
    вне каркаса — только списком VNE_KARKASA с причиной и обязательной проверкой: корень, вход, «Документация API» → /partner/api),
    и сами страницы данных из базы не читают (только оболочка; данные — через ручки выше), так что пропуск каркаса ничего не открывает.
Отказ ручек «вживую» — тесты `tests/unit/lk-admin-partners-db.test.ts` и др.; на стенде — `infra/test-env/stend-papi-zhivaya.sh`.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
APP = ROOT / "app"
STRAZHI = {"admin": ("isAdminRequest(", "isAdmin("), "lk": ("partnerOfRequest(", "gate(", "requirePerm(", "actorFromRequest(", "lkWriter(", "proverkaWho(")}   # proverkaWho — «Проверка API» (Z177-n43): включено ли → Origin → админ компании ИЛИ владелец «Админ» → частота; ничего не делает раньше
PUBLICHNYE = {  # путь ручки → почему без входа
    "api/lk/login/route.ts": "вход по телефону: шлёт код, частота по адресу и номеру",
    "api/lk/login/verify/route.ts": "проверка кода входа: выдаёт cookie, частота по адресу",
    "api/lk/login/link/route.ts": "вход по одноразовой ссылке из бота (Z177-n76): токен из тела запроса, частота по адресу, неудачи считаются как у кода",
    "api/lk/client-error/route.ts": "приём ошибок браузера кабинета (Z3491): ошибка бывает и на экране входа; в базу не пишет, одна строка в журнал, частота по адресу, чужой Origin — 403",
    "api/lk/tg/webhook/route.ts": "вебхук бота кабинета: секрет Telegram в заголовке; на основном имени Caddy его не пускает",
    "admin/enter/route.ts": "вход «Админ» по телефону: шлёт код администратору и проверяет его (ADMIN_PHONES), частота по адресу и номеру",
    "admin/exit/route.ts": "выход: только стирает cookie",
    "lk/exit/route.ts": "выход: только стирает cookie",
}
VNE_KARKASA = {  # страница кабинета вне `(kabinet)` → (почему, что обязано стоять в ней до показа)
    "lk/page.tsx": ("корень кабинета: только переадресация — вошёл → /lk/limit, нет → /lk/vhod", "redirect((await partnerSession("),   # partnerSession(true) — остановленный тоже входит (Z134), всё равно проверка входа до показа
    "lk/vhod/page.tsx": ("страница входа: её смотрят как раз без входа", "export default"),
    "lk/vhod/t/[token]/page.tsx": ("страница ссылки из бота (Z177-n76): без входа по устройству, базу не читает, токен не гасит — гасит только POST", "export default"),
    "lk/vhod/ustarela/page.tsx": ("«Ссылка устарела» (Z177-n76): нейтральная, без данных", "export default"),
    "lk/dokumentaciya/page.tsx": ("«Документация API» (Z119, 76daa8409): не вошёл — переадресация на открытую /partner/api с тем же текстом; "
                                  "каркас отправил бы программиста партнёра на вход", "if (!partner) redirect(PUBLIC_DOCS_HREF)"),
    "lk/api-proverka/page.tsx": ("«Проверка API» (Z177-n43, только тест-сайт): каркас ставит сама — админ компании в каркас кабинета, владелец «Админ» в каркас «Админ» "
                                 "(макет `(kabinet)` пускает только сотрудника компании); выключатель LK_API_PROVERKA — 404; без входа — на /lk/vhod", "const p = await partnerSession(true);"),
}
DO_STRAZHA = re.compile(r"await (ctx\.params|params|guard\(req|bodyOf\(req\)|readJson\(req\)|req\.json\(\))")
BAZA = re.compile(r"from \"(drizzle-orm|@/lib/trial/sql|@/lib/db[^\"]*)\"|\bsql`|\brows<")


def ruchki() -> list[Path]:
    return sorted(p for p in APP.glob("**/route.ts") if re.match(r"(api/)?(lk|admin)/", p.relative_to(APP).as_posix()))


def metody(text: str) -> list[tuple[str, str]]:
    """[(метод, тело обработчика)] — от `export async function METHOD` до следующего такого же или конца файла."""
    m = list(re.finditer(r"^export (?:async )?function (GET|HEAD|POST|PUT|PATCH|DELETE)\b", text, re.M))
    return [(x.group(1), text[x.end(): m[i + 1].start() if i + 1 < len(m) else len(text)]) for i, x in enumerate(m)]


def test_spisok_ruchek_ne_pust():
    rel = {p.relative_to(APP).as_posix() for p in ruchki()}
    assert len(rel) >= 25 and "api/admin/partners/route.ts" in rel and "api/lk/keys/route.ts" in rel, sorted(rel)
    assert set(PUBLICHNYE) <= rel, f"публичная ручка из списка пропала — убрать строку: {set(PUBLICHNYE) - rel}"


def test_kazhdyj_metod_proveryaet_vhod_ran_she_dela():
    plohie = []
    for p in ruchki():
        rel = p.relative_to(APP).as_posix()
        if rel in PUBLICHNYE:
            continue
        straz = STRAZHI["admin" if "admin/" in rel else "lk"]
        ms = metody(p.read_text(encoding="utf-8"))
        if not ms:
            plohie.append(f"{rel}: нет обработчиков export async function METHOD")
        for metod, telo in ms:
            pos = [telo.find(s) for s in straz if s in telo]
            if not pos:
                plohie.append(f"{rel} {metod}: нет проверки входа ({' / '.join(straz)})")
                continue
            pered = telo[: min(pos)]
            lishnee = [a for a in re.findall(r"await [\w.]+\(?[^;\n]*", pered) if not DO_STRAZHA.match(a)]
            if lishnee:
                plohie.append(f"{rel} {metod}: до проверки входа — {lishnee[0][:60]}")
    assert not plohie, "\n".join(plohie)


def test_publichnye_ruchki_ne_razroslis():
    for rel in PUBLICHNYE:
        t = (APP / rel).read_text(encoding="utf-8")
        assert not BAZA.search(t), f"{rel}: публичная ручка сама читает базу — проверить, что без входа ничего не отдаёт"
    enter = (APP / "admin/enter/route.ts").read_text(encoding="utf-8")
    assert "verifyAdminCode(" in enter and "requestAdminCode(" in enter and "ownerKeyMatches(" not in enter, "вход «Админ»: только по телефону и коду, ключа владельца нет"
    assert "checkLimits(" in enter and "foreignOrigin(" in enter, "вход «Админ»: частота и проверка Origin"


def test_karkasy_trebuyut_vhoda_a_stranicy_ne_chitayut_bazu():
    assert "requireAdmin()" in (APP / "admin/(kabinet)/layout.tsx").read_text(encoding="utf-8")
    # каркас кабинета обязан звать requirePartner (с аргументом или без: requirePartner(true) — остановленный входит и только читает, Z134)
    assert re.search(r"await requirePartner\(", (APP / "lk/(kabinet)/layout.tsx").read_text(encoding="utf-8")), "каркас кабинета не требует входа: нет await requirePartner("
    stranicy = sorted(APP.glob("admin/**/page.tsx")) + sorted(APP.glob("lk/**/page.tsx"))
    assert len(stranicy) >= 9, stranicy
    for p in stranicy:
        rel = p.relative_to(APP).as_posix()
        t = p.read_text(encoding="utf-8")
        assert not BAZA.search(t), f"{rel}: страница сама читает базу — данные только через ручки с проверкой входа"
        if rel in VNE_KARKASA:
            nado = VNE_KARKASA[rel][1]
            assert nado in t, f"{rel}: вне каркаса ({VNE_KARKASA[rel][0]}), но нет «{nado}»"
            pokaz = t.find("return (")
            assert pokaz == -1 or t.find(nado) < pokaz, f"{rel}: страница показывается раньше «{nado}»"
        elif rel.startswith("lk/"):
            assert rel.startswith("lk/(kabinet)/"), f"{rel}: страница кабинета вне каркаса с requirePartner() — или строкой в VNE_KARKASA с причиной"
    assert {r for r in VNE_KARKASA if (APP / r).exists()} == set(VNE_KARKASA), "страница из VNE_KARKASA пропала — убрать строку"
    docs = (ROOT / "components/partner-docs/ApiDocs.tsx").read_text(encoding="utf-8")
    assert not BAZA.search(docs) and 'PUBLIC_DOCS_HREF = "/partner/api"' in docs, "документация API: без входа — открытый текст без базы"


# Страницы вне `(kabinet)`, которым меню не нужно или которые ставят каркас сами (причина — в VNE_KARKASA / здесь): форма входа «Админ».
BEZ_MENYU_ADMIN = {"admin/vhod/page.tsx": "форма входа владельца: её смотрят как раз без входа, меню у неё быть не может"}


def test_kazhdyj_punkt_menyu_otkryvaetsya_v_karkase_s_menyu():
    """Владелец 28.12 (TG 7538/7539): «в Счета перехожу — меню пропадает». Страницы «Счета», «Подписки» и «Начисления» лежали вне
    `app/admin/(kabinet)` (там layout с LkShell) и открывались голыми. Правило общее: КАЖДЫЙ пункт `components/lk/menu.ts` (обе области)
    открывается страницей внутри `(kabinet)` своей области (каркас с меню) либо страницей, что сама ставит `<LkShell area="…">`
    (список VNE_KARKASA); вложенные страницы разделов (`partners/[id]`, `uploads/[id]`) — тоже в `(kabinet)`. Новая страница без меню роняет тест."""
    menu = (ROOT / "components/lk/menu.ts").read_text(encoding="utf-8")
    for area, const in (("lk", "LK_ITEMS"), ("admin", "ADMIN_ITEMS")):
        m = re.search(r"export const " + const + r": MenuItem\[\] = \[(.*?)\n\];", menu, re.S)
        assert m, f"в menu.ts нет списка {const}"
        hrefs = re.findall(r'href: "(/[^"]+)"', m.group(1))
        assert len(hrefs) >= 5, (const, hrefs)
        for href in hrefs:
            assert href.startswith(f"/{area}/"), f"{href}: пункт {const} ведёт не в «{area}»"
            rel = href[1:]
            v_karkase = APP / area / "(kabinet)" / rel[len(area) + 1:] / "page.tsx"
            sama = APP / rel / "page.tsx"
            if v_karkase.exists():
                assert not sama.exists(), f"{href}: страница в двух местах"
                continue
            assert sama.exists(), f"{href}: пункт меню без страницы (нет ни app/{area}/(kabinet)/…, ни app/{rel}/page.tsx)"
            assert f"{area}/{rel[len(area) + 1:]}/page.tsx" in VNE_KARKASA, f"{href}: страница вне каркаса `(kabinet)` — меню пропадёт; перенести в app/{area}/(kabinet)/"
            t = sama.read_text(encoding="utf-8")
            assert "<LkShell" in t and f'area="{area}"' in t, f"{href}: вне каркаса и без своего <LkShell area=\"{area}\"> — страница без меню"
    for area in ("admin", "lk"):
        layout = (APP / area / "(kabinet)" / "layout.tsx").read_text(encoding="utf-8")
        assert "<LkShell" in layout and f'area="{area}"' in layout, f"каркас {area}: нет <LkShell area=\"{area}\">"
    for p in sorted(APP.glob("admin/**/page.tsx")):
        rel = p.relative_to(APP).as_posix()
        assert rel.startswith("admin/(kabinet)/") or rel in BEZ_MENYU_ADMIN, f"{rel}: страница «Админ» вне каркаса с меню — перенести в app/admin/(kabinet)/ (или строкой в BEZ_MENYU_ADMIN с причиной)"
    # у каждой страницы кабинета (вложенные тоже) каркас с меню — через layout группы; ни одной вне группы, кроме списка с причиной
    for p in sorted(APP.glob("lk/**/page.tsx")):
        rel = p.relative_to(APP).as_posix()
        assert rel.startswith("lk/(kabinet)/") or rel in VNE_KARKASA, f"{rel}: страница кабинета вне каркаса с меню"


def test_isadminrequest_vsegda_s_await():
    """Z130 (CI 25.12, c9aeea63f): isAdminRequest стала async (отозванные сессии, дыра 9), а ручки Z134 звали её без await — `!Promise` всегда ложь, ручка пускала всех без входа (200 вместо 404)." 
    Любой вызов — только `await isAdminRequest(`; сам `export const isAdminRequest` и упоминания в комментариях не считаются."""
    plohie = []
    for base in (ROOT / "app", ROOT / "lib", ROOT / "components"):
        for p in sorted(base.glob("**/*.ts*")):
            for n, s in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
                kod = s.split("//")[0]
                if re.search(r"(?<!await )(?<![\w.])isAdminRequest\(", kod) and "export const isAdminRequest" not in kod:
                    plohie.append(f"{p.relative_to(ROOT)}:{n}")
    assert not plohie, f"isAdminRequest без await (Promise всегда истинен — вход не проверяется): {plohie}"
