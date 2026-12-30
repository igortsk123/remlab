#!/usr/bin/env python3
"""Z101 · план А (А1, А4, А6): тестовый Caddyfile стенда `remlab-test` из боевого `caddy/Caddyfile.rem-lab`.

Тест = тот же файл (v3.5 п. 2.2, Д5): берутся ВСЕ общие сниппеты и обработчики основного имени `rem-lab.online`, меняются ТОЛЬКО объявленные места:
  1. адрес сайта — оба адреса стенда (главный LAN `https://192.168.0.44:8443`, ZeroTier `https://10.129.102.85:8443`) вместо `rem-lab.online`; свой сертификат (А6);
  2. глобальный блок — без Let's Encrypt, без admin-порта; `default_sni` = основной адрес (вход по IP без SNI за пробросом Docker);
  3. сервис кадров `draft:8099` (пять ручек `/api/draft*`, `/api/warm*`, `/api/render*`, `/api/job*`, `/api/share*`) — записанные ответы-заглушки из каталога стенда
     (`/srv/stubs/<МЕТОД>/<путь>.json`; записи нет → 404 «нет записи», платного чтения нет);
  4. «ворота» личной ссылки (А6/Г1): без ссылки или куки — 403 на всё (страницы, API, файлы); ссылка `?k=<токен>` ставит куку и убирается из адреса;
  5. CSP стенда `connect-src/img-src 'self'` (А4 г): страница не может обратиться к чужому хосту.
  6. чужой `Host` (Z130 №13): на порту стенда запрос с именем, которого нет в списке адресов, получает 421 «Не тот адрес», а не пустой 200 — проверка, принявшая пустой 200 за успех, больше не обманывается.
  7. старый Try (Z183, цели №5): две папки `/srv/test/try-pokaz` и `/srv/test/try-klassifajdy` (и картинки товаров `/srv/test/etazhi-sotnya-a6/dimg`) (показ и «классифайды» — одна оболочка) отдаются как `/test/try-pokaz/` и
     `/test/try-klassifajdy/` — ПОСЛЕ ворот, только эти две папки (остальное `/test/` на стенд не переносим: compose, А5), без списка папки. Файлы кладут в
     `${TEST_ENV_DIR}/test/<папка>/` руками (sudo, слово владельца); на сайте `remont-lab.online/test/…` старые страницы остаются как есть.
  8. переключатель TEST_GATE (Z177-n88, владелец TG 999/1000: «ключ на тестовом сайте не нужен»): `on` (по умолчанию) — ворота как выше; `off` — без проверки ссылки/куки и без 403
     «Нет доступа» (сайт открыт тому, кто дошёл до порта; порт закрыт ufw до адресов владельца), CSP, 421 на чужой Host и всё остальное — как есть; в ответах заголовок
     `X-Test-Gate: off` (по нему e2e/stend/zakryto.pk.ts знает, что 403 без ссылки ждать не надо). Значение: `--gate`, иначе env TEST_GATE, иначе ключ TEST_GATE в
     `$TEST_ENV_DIR/stend.env` (читается ТОЛЬКО этот ключ); всё, кроме точного `off`, — `on` (отказ в сторону закрытого). Функция `render()` чистая: по умолчанию `on`.
  9. страницы проверки конвейера (Z177-n54щ): `/lab/{mesh-audit,mesh-check,cutout-check,z44-nekorrektnye}` и их ручки `/api/lab/{mesh-audit,cutout-check,mesh-review,z44-nekorrektnye}/*` идут к приложению
     (на проде и в боевом файле они — 404, Д2). Без этого флаг `LAB_OPEN_FOR_ADMIN=1` (открывает их вошедшему админу) на стенде ничего бы не открыл. Само приложение по-прежнему решает, кого пускать
     (`reviewerOk`: админ при флаге или кука проверяющего; машинные ручки — Bearer); публичные `/api/lab/count`, `/api/lab/review` и страница `/lab` остаются 404. Боевой `caddy/Caddyfile.rem-lab` не тронут.
 10. модели страниц /lab/* (Z177-q10): `/test/mesh-audit/releases/<токен 16 hex>/<папка>/model.glb` отдаются из `/srv/test/mesh-audit/releases` — только `.glb`, GET/HEAD, после ворот; в боевом файле их нет
     (на проде `/test/*` — 404, Д2). Файлы и строку в базу стенда кладёт `tools/ops/stend_lab_modeli.py` (лист директору).
  11. «готово N из M» (Z183, мост кадров): второй адрес `http://:8099` внутри сети стенда (в compose у Caddy псевдоним `draft` в `internal`) отдаёт ТОЛЬКО чтение из `/srv/kadry`
     (файлы кладёт мост с pakardev `tools/scout/stend_most_kadry.py`): ровно `GET /render/cycles/tour-status?trial=<22 знака>`, остальное — 404; ручек платного чтения нет.
Секретов в файле нет: токен и срок читаются Caddy из окружения (`{$TEST_ACCESS_TOKEN}`, `{$TEST_ACCESS_EXPIRES}`).

  python3 infra/test-env/render_caddyfile.py > Caddyfile.test
  python3 infra/test-env/render_caddyfile.py --adresa https://127.0.0.1:18443 --cert /certs/cert.pem --key /certs/key.pem
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "caddy" / "Caddyfile.rem-lab"
# первый — главный (LAN, владелец TG 4690) и default_sni; ZeroTier — в списке сайта, но порт на нём сейчас не опубликован (compose)
ADRESA = ["https://192.168.0.44:8443", "https://10.129.102.85:8443"]
MAIN = "rem-lab.online"
# CSP стенда (А4 г): всё только со своего источника; blob:/data: — для 3D (glb через blob), картинок и воркеров страницы.
CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline' 'unsafe-eval' blob:; style-src 'self' 'unsafe-inline'; "
       "img-src 'self' data: blob:; media-src 'self' blob:; font-src 'self' data:; connect-src 'self' blob: data:; "
       "worker-src 'self' blob:; frame-src 'self'; frame-ancestors 'self'")

STUB = """(draft_stub) {
	# записанный ответ: /srv/stubs/<МЕТОД>/<путь>.json; нет записи — честный отказ, не платное чтение (v3.5 п. 2.2, 2.3)
	# (route — чтобы порядок был как написан: сперва путь по исходному методу, потом метод → GET, иначе file_server ответит 405 на POST)
	route {
		rewrite * /{http.request.method}{http.request.uri.path}.json
		method * GET
		root * /srv/stubs
		file_server
	}
}
"""

# старый Try на стенде (Z183): имена папок под `/srv/test` — те же, что на сайте в `/test/`; без «/» на конце — переход на адрес со «/» (страница берёт файлы по относительным адресам)
# третья — только картинки товаров `dimg/`: данные тура показа (`t/d/*.json`) ссылаются на них абсолютным адресом /test/etazhi-sotnya-a6/dimg/…; остальное в той папке не отдаём
STARYJ_TRY_PAPKI = ("try-pokaz", "try-klassifajdy", "etazhi-sotnya-a6/dimg")
STARYJ_TRY = (
    "\t# старый Try (Z183): показ и «классифайды» — только эти две папки, после ворот; прочее /test/ на стенде не отдаётся\n"
    "\t@staryj_try_bez_kosoj path " + " ".join(f"/test/{p}" for p in STARYJ_TRY_PAPKI[:2]) + "\n"
    "\thandle @staryj_try_bez_kosoj {\n\t\tredir * {http.request.uri.path}/?{http.request.uri.query} 308\n\t}\n"
    + "".join(f"\thandle_path /test/{p}/* {{\n\t\troot * /srv/test/{p}\n\t\theader X-Robots-Tag \"noindex, nofollow\"\n"
                   f"\t\theader Cache-Control \"no-cache\"\n\t\tfile_server\n\t}}\n" for p in STARYJ_TRY_PAPKI)
)

# статус «готово N из M» для приложения стенда (Z183): приложение спрашивает `http://draft:8099/render/cycles/tour-status?trial=<номер>`; здесь это Caddy с папкой `/srv/kadry` (только чтение).
# Одна ручка, один параметр, номер — ровно 22 знака `A-Za-z0-9_-` (в имя файла `..`, `/` и точка не попадут); нет файла или иной запрос — 404 без тела. Ключа и токена не проверяем: данных там нет, кроме готового ответа.
KADRY = """# статус «готово N из M» (Z183): только чтение из /srv/kadry, файлы кладёт мост с pakardev
http://:__PORT__ {
	@tour_status {
		method GET
		path /render/cycles/tour-status
		expression `{http.request.uri.query}.matches('^trial=[A-Za-z0-9_-]{22}$')`
	}
	handle @tour_status {
		rewrite * /{http.request.uri.query.trial}.json
		root * /srv/kadry
		header Cache-Control "no-store"
		file_server
	}
	handle {
		header Cache-Control "no-store"
		respond "Нет записи" 404
	}
}
"""
KADRY_PORT = 8099

# ворота личной ссылки (А6, Г1): ключ в адресе → кука → редирект без ключа; без куки — 403 на всё; срок — {$TEST_ACCESS_EXPIRES} (секунды Unix)
# Последний обработчик основного имени в боевом файле: «всё остальное — закрыто»
KONEC_BLOKA = "\thandle {\n\t\trespond \"Не найдено\" 404\n\t}\n"

# Страницы проверки конвейера на стенде (Z177-n54щ): те четыре страницы, куда ведут пункты «Каталога» меню «Админ», и ручки, которые эти страницы зовут. Не открываем: `/lab`, `/api/lab/count`,
# `/api/lab/review`, `/api/lab/demo-modeli/*`, `/lab/mesh-review` (вход ключом). `Next-Action` не пускаем — серверных действий у страниц нет.
# Модели страниц /lab/* (только стенд, Z177-q10): партия лежит в `${TEST_ENV_DIR}/test/mesh-audit/releases/<токен 16 hex>/<папка товара>/model.glb` (кладёт `tools/ops/stend_lab_modeli.py`).
# Отдаём только `.glb` на ровно такой глубине, только GET/HEAD, после ворот; `manifest.json`, списки папок, точки в имени папки (`..`) — 404. `{16}` в регулярном выражении Caddy читал бы как
# подстановку, поэтому токен — шестнадцать классов подряд.
LAB_MODELI = ("\t# модели страниц /lab/* (только стенд, Z177-q10): файлы партии, решает ли показывать — страница\n"
              "\t@lab_modeli {\n\t\tmethod GET HEAD\n\t\tpath_regexp ^/test/mesh-audit/releases/" + "[0-9a-f]" * 16 + "/[^/.][^/]*/model\\.glb$\n\t}\n"
              "\thandle @lab_modeli {\n\t\turi strip_prefix /test/mesh-audit/releases\n\t\troot * /srv/test/mesh-audit/releases\n"
              "\t\theader X-Robots-Tag \"noindex, nofollow\"\n\t\theader Cache-Control \"public, max-age=3600\"\n\t\tfile_server\n\t}\n")

# постеры и фото товара карточек /lab/mesh-* (Z177-n88л, фото — n88м): рендеры 320 и 1024 px и копии фото магазина (`foto`), только GET/HEAD, после ворот; имя — латиница/цифры/`._-`, расширение png/jpg/jpeg/webp, без вложенных папок.
LAB_POSTERY = ("\t# постеры страниц /lab/mesh-* (только стенд, Z177-n88л)\n"
               "\t@lab_postery {\n\t\tmethod GET HEAD\n\t\tpath_regexp ^/test/mesh-audit/(posters(-hd)?|foto|vyrezki)/[A-Za-z0-9][A-Za-z0-9._-]*\\.(png|jpe?g|webp|gif)$\n\t}\n"
               "\thandle @lab_postery {\n\t\turi strip_prefix /test/mesh-audit\n\t\troot * /srv/test/mesh-audit\n"
               "\t\theader X-Robots-Tag \"noindex, nofollow\"\n\t\theader Cache-Control \"no-cache\"\n\t\tfile_server\n\t}\n")

LAB_STEND = """\t# проверка конвейера (только стенд, Z177-n54щ; все `/lab*` и `/api/lab/*` — директор 12:55): решает приложение (`reviewerOk`), здесь — только дорога до него
\t@lab_proverka {
\t\tpath /lab /lab/* /api/lab/*
\t\tnot header Next-Action *
\t}
\thandle @lab_proverka {
\t\trequest_body {
\t\t\tmax_size 1MB
\t\t}
\t\treverse_proxy remlab-app:3000 {
\t\t\timport retry_restart
\t\t}
\t}
\t# подсказки меню Next (`/calc?_rsc=…`; `/lab?_rsc=…` уже идёт выше): без ответа приложения они 404 в консоли каждой страницы /lab (директор 12:55). Только GET/HEAD с `_rsc`, самой страницы /calc на стенде по-прежнему нет
\t@lab_rsc {
\t\tmethod GET HEAD
\t\tpath /calc /calc/*
\t\tquery _rsc=*
\t}
\thandle @lab_rsc {
\t\treverse_proxy remlab-app:3000 {
\t\t\timport retry_restart
\t\t}
\t}
\t# просмотрщик 3D: страница /lab/mesh-check грузит `/vendor/model-viewer.min.js` (app/lab/mesh-check/page.tsx; /lab/mesh-audit с Z177-q32 только перенаправляет на неё); без него «крутить 3D» — пустой квадрат (чужой глаз a11, Z177-q10)
\t@lab_viewer {
\t\tmethod GET HEAD
\t\tpath /vendor/model-viewer.min.js
\t}
\thandle @lab_viewer {
\t\treverse_proxy remlab-app:3000 {
\t\t\timport retry_restart
\t\t}
\t}
"""

GATE = """(test_gate) {
	@gate_link {
		query k={$TEST_ACCESS_TOKEN}
		expression `int({time.now.unix}) < {$TEST_ACCESS_EXPIRES}`
	}
	handle @gate_link {
		header Set-Cookie "rt_k={$TEST_ACCESS_TOKEN}; Path=/; Max-Age=2592000; Secure; HttpOnly; SameSite=Lax"
		header Referrer-Policy "no-referrer"
		header Cache-Control "private, no-store"
		redir {http.request.uri.path} 302
	}
	# воркер /try на pakardev (v3.5 п. 2.3) ключа-ссылки не имеет — только `Authorization: Bearer <именной токен>`; токен проверяет приложение (`dev-stend`)
	# закрыто, если (НЕТ действующей куки со ссылкой) И (это не запрос воркера с именным токеном) И (это не GET /api/health — только версия и состояние, без данных)
	@gate_closed {
		not {
			header_regexp gate Cookie (?:^|;\\s*)rt_k={$TEST_ACCESS_TOKEN}(?:;|$)
			expression `int({time.now.unix}) < {$TEST_ACCESS_EXPIRES}`
		}
		not {
			path /api/trial/worker/*
			header Authorization "Bearer *"
		}
		# предохранитель воркера (worker.py health_ok) спрашивает GET /api/health без токена и ссылки; не открыт — воркер стоит «prod_health» (Z101, 23.12)
		not {
			method GET
			path /api/health
		}
	}
	handle @gate_closed {
		header Cache-Control "no-store"
		respond "Нет доступа" 403
	}
	header {
		defer
		Content-Security-Policy "__CSP__"
		Referrer-Policy "no-referrer"
	}
}
""".replace("__CSP__", CSP)


# TEST_GATE=off: тот же сниппет `test_gate`, но только заголовки (CSP, Referrer-Policy) и признак режима; ни ссылки, ни куки, ни 403
GATE_OFF = """(test_gate) {
	header {
		defer
		Content-Security-Policy "__CSP__"
		Referrer-Policy "no-referrer"
		X-Test-Gate "off"
	}
}
""".replace("__CSP__", CSP)


def split_blocks(text: str) -> list[tuple[str, str]]:
    """Верхний уровень файла: [(заголовок, полный текст блока с комментарием перед ним)] — по строкам без отступа."""
    out, cur, head = [], [], None
    for line in text.splitlines(keepends=True):
        if head is None:
            if line.rstrip().endswith("{") and not line.startswith(("\t", " ", "#")):
                head = line.rstrip()[:-1].strip()
            cur.append(line)
            if head is not None:
                continue
            if not line.strip() or line.startswith("#"):
                continue
        else:
            cur.append(line)
            if line.startswith("}"):
                out.append((head, "".join(cur)))
                cur, head = [], None
    return out


def render(adresa: list[str] | None = None, cert: str = "/certs/cert.pem", key: str = "/certs/key.pem", gate: str = "on", kadry_port: int = KADRY_PORT) -> str:
    assert gate in ("on", "off"), f"gate: on | off, не {gate!r}"
    text = SRC.read_text(encoding="utf-8")
    blocks = split_blocks(text)
    heads = [h for h, _ in blocks]
    assert heads[0] == "" or heads[0].startswith("(") or True
    # приёмник мешей (`mesh-receiver`) на стенде не ставим (А1); его сниппет основное имя и так не подключает
    snippets = [b for h, b in blocks if h.startswith("(") and "mesh-receiver" not in b]
    main = [b for h, b in blocks if h == MAIN]
    assert len(main) == 1, f"нет блока {MAIN} в {SRC.name}"
    body = main[0]
    body = body[body.index("{\n") + 2: body.rindex("}")]
    # сервис кадров → записанные ответы (пять ручек плана А1)
    # `redir` исполняется раньше любых `handle` и открыл бы корень мимо ворот: делаем его обычным обработчиком — после ворот
    assert "\tredir / /try 302\n" in body, "в блоке основного имени нет `redir / /try 302` — проверить Д1"
    body = body.replace("\tredir / /try 302\n", "\t@kornevoj path /\n\thandle @kornevoj {\n\t\tredir * /try 302\n\t}\n")
    # страницы проверки конвейера — только на стенде (Z177-n54щ): ПЕРЕД последним «всё остальное — закрыто»; в боевом файле их нет
    assert body.count(KONEC_BLOKA) == 1, "в блоке основного имени нет единственного последнего `handle { respond 404 }` — проверить Д1"
    body = body.replace(KONEC_BLOKA, LAB_MODELI + LAB_POSTERY + LAB_STEND + KONEC_BLOKA)
    pat = r"reverse_proxy draft:8099 \{\n\t+import retry_restart\n\t+\}"
    body = re.sub(pat, "import draft_stub", body)
    sn, n = [], 0
    for s in snippets:
        s2, k = re.subn(pat, "import draft_stub", s)
        sn.append(s2)
        n += k
    assert n >= 3, f"в сниппетах ждали ≥3 обращений к draft:8099 (/api/render/frame, /api/job, /api/draft/paid), нашли {n} — проверить Д1"
    addr = ", ".join(adresa or ADRESA)
    # default_sni: владелец открывает сайт по IP — браузер не шлёт SNI, а Caddy за пробросом rootless-Docker видит свой адрес
    # контейнера (172.x), не 192.168.0.44, и без имени не находит сертификат → «TLS alert internal error» (первый запуск 22.12)
    sni = urlsplit((adresa or ADRESA)[0]).hostname
    # `servers { trusted_proxies … }` — как в боевых файлах: Caddy доверяет `X-Forwarded-For` только от адресов из TAUCLOUD_NODES (по умолчанию — никому). На стенде в роли «узла»
    # можно назначить адрес, с которого приходит запрос (его видно в журнале Caddy как remote_ip) — и проверить код адреса посетителя целиком (dlya-vykladki.md, «проверка на тесте до прода»).
    glob = ("{\n\tadmin off\n\tauto_https disable_redirects\n\tskip_install_trust\n\tdefault_sni " + sni + "\n"
            "\tservers {\n\t\ttrusted_proxies static {$TAUCLOUD_NODES:192.0.2.1/32}\n\t}\n}\n")
    # чужой Host на портах стенда (Z130 №13): без этого блока Caddy отвечает пустым 200 — проверки могли принять его за «стенд жив». Блок без имени, только порт: берёт всё, что не совпало с адресами сайта выше.
    ports = sorted({urlsplit(a).port or 443 for a in (adresa or ADRESA)})
    chuzhoj = "".join(f"https://:{p} {{\n\ttls {cert} {key}\n\theader Cache-Control \"no-store\"\n\trespond \"Не тот адрес\" 421\n}}\n\n" for p in ports)
    out = [
        "# СОБРАНО infra/test-env/render_caddyfile.py из caddy/Caddyfile.rem-lab — руками не править (тест = тот же файл, объявленные отличия — в шапке скрипта).\n",
        glob, "\n", "".join(s + "\n" for s in sn), STUB, "\n", GATE_OFF if gate == "off" else GATE, "\n",
        f"{addr} {{\n\ttls {cert} {key}\n\timport test_gate\n", STARYJ_TRY, body, "}\n",
        "\n", chuzhoj, "\n", KADRY.replace("__PORT__", str(int(kadry_port))),
    ]
    # draft_stub использован в сниппетах до объявления — Caddy это допускает (сниппеты собираются до разбора сайтов)
    return "".join(out)


def rezhim_vorot(arg: str | None = None, env: dict | None = None, env_dir: str | None = None) -> str:
    """`on` | `off`: аргумент, иначе env TEST_GATE, иначе ключ TEST_GATE в stend.env; не нашли или не точное `off` — `on` (закрыто). Читается один ключ, остальное из файла не берётся и не печатается."""
    env = os.environ if env is None else env
    v = arg if arg is not None else env.get("TEST_GATE")
    if v is None:
        d = env_dir or env.get("TEST_ENV_DIR") or "/mnt/test-sreda/stend"
        try:
            for line in Path(d, "stend.env").read_text(encoding="utf-8").splitlines():
                if line.startswith("TEST_GATE="):
                    v = line.split("=", 1)[1]      # последняя запись главнее — как у shell `. файл`
        except OSError:
            v = None
    return "off" if (v or "").strip().strip("\"\'").lower() == "off" else "on"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--adresa", nargs="+", default=ADRESA, help="адреса сайта стенда")
    ap.add_argument("--cert", default="/certs/cert.pem")
    ap.add_argument("--key", default="/certs/key.pem")
    ap.add_argument("--gate", choices=("on", "off"), default=None, help="ворота стенда (по умолчанию — TEST_GATE из окружения или stend.env, иначе on)")
    a = ap.parse_args(argv)
    sys.stdout.write(render(a.adresa, a.cert, a.key, rezhim_vorot(a.gate)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
