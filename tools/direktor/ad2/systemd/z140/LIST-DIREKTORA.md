# Z140 · лист директора: единый выпуск AD2 (проба → выполнить → откат)

Код AD2 берётся только из выпуска `~/.local/share/remlab/ad2-vypuski/<sha>/`; указатель `current` — на какой выпуск смотрят сводка, сторож, будильник и сверка.
Юнитов и процессов рабочий не трогал. Ниже — что делает директор. `SHA` — коммит с этим кодом, уже влитый в `origin/main`.
Пути в командах — от копии, где лежит этот файл; `V=tools/direktor/ad2/vypusk.sh`.

## 1. Проба (ничего не меняет в работающем)

1. Собрать выпуск (только создаёт каталог выпуска; повтор безопасен): `bash $V sobrat SHA`
2. Посмотреть: `bash $V status` → `current: НЕТ`, выпуск в списке «храним».
3. Сверка вхолостую (ничего не пишет и не шлёт): `~/venvs/ci-ops/bin/python ~/.local/share/remlab/ad2-vypuski/SHA/tools/direktor/ad2/version_check.py --proba`
   → красное «current не задан» — так и должно быть до переключения.
4. Файлы юнитов читаются: `systemd-analyze --user verify tools/direktor/ad2/systemd/ad2-version-check.service`

## 2. Выполнить (директор; по порядку)

1. Включить выпуск: `bash $V pereklyuchit SHA` (проверяет файлы по манифесту; прежний current запоминает как `current.prev`).
2. Будильник и сторож — из выпуска (z76.conf остаётся, новый файл применяется после него):
   `cp tools/direktor/ad2/systemd/z140/ad2-budilnik.service.d/zz-z140.conf ~/.config/systemd/user/ad2-budilnik.service.d/`
   `cp tools/direktor/ad2/systemd/z140/ad2-storozh.service.d/zz-z140.conf ~/.config/systemd/user/ad2-storozh.service.d/`
3. Сверка раз в минуту: `cp tools/direktor/ad2/systemd/ad2-version-check.{service,timer} ~/.config/systemd/user/`
4. `systemctl --user daemon-reload`, затем `systemctl --user enable --now ad2-version-check.timer`.
   Таймеры будильника и сторожа — oneshot: перезапускать нечего, следующий запуск (≤1–2 мин) уже идёт из `current` и пишет отпечаток.
5. Обход (сводка): в промпте обхода (`~/.local/share/remlab/obhod-prompt.txt` на pakardev и common, и где ещё) заменить путь на
   `~/.local/share/remlab/ad2-vypuski/current/tools/direktor/ad2/ad2-obhod.sh`. Пока обход идёт из основной копии — сверка красная («запущен не из выпуска»): это и есть защита.
6. Через 3 минуты: `~/venvs/ci-ops/bin/python ~/.local/share/remlab/ad2-vypuski/current/tools/direktor/ad2/version_check.py --proba`
   → «выпуск X / сводка … / сторож X / будильник X»; сводка дойдёт до X со следующим обходом (до этого — «⏳ ждём перезапуска», потом красное).
   Отпечатки: `ls ~/.local/state/remlab/ad2/otpechatki/` — `svodka.json`, `storozh.json`, `budilnik.json`, `version_check.json`.

Новый выпуск потом: `sobrat <новый sha>` → `pereklyuchit <новый sha>` → следующие запуски сами берут новый код; красное в сверке — кто не перешёл.
Выпусков держим 5 последних; лишние `vypusk.sh status` называет, удаляет только директор (каталоги выпусков — только для чтения: сперва `chmod -R u+w`).

## 3. Откат

1. Юниты — как было (z76.conf остаётся): удалить `~/.config/systemd/user/ad2-budilnik.service.d/zz-z140.conf` и `ad2-storozh.service.d/zz-z140.conf`, `systemctl --user daemon-reload`.
2. Сверку выключить: `systemctl --user disable --now ad2-version-check.timer`, удалить `ad2-version-check.service/.timer` из `~/.config/systemd/user/`, `daemon-reload`.
3. Обход — вернуть прежний путь в промпте.
4. Выпуск назад (если дело в самом выпуске, а не в юнитах): `bash $V pereklyuchit --nazad`.
5. Красная строка в сводке гаснет сама, когда сверка зелёная; если сверку выключили — через 5 минут она сама замолчит и строка пропадёт только после удаления `~/.local/state/remlab/ad2/version-check.json` (его удаляет директор).
