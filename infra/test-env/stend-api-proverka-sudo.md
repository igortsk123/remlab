# Страница «Проверка API» на тест-сайте — включить и откатить (Z177-n43; запускает директор, sudo на pakardev)

Зачем. Владелец проверяет API партнёров кнопками в браузере, а не ключами и curl. Страница `/lk/api-proverka` и пункт меню в кабинете
появляются ТОЛЬКО при `LK_API_PROVERKA=1` в окружении приложения. На проде имя не задано — страницы нет. Секретов в этом листе нет.

Что должно быть до включения (без sudo, смотрит директор):
1. В main есть сборка с этой страницей (3v) и этот лист: стенд сам обновится на последний зелёный CI main (таймер раз в 5 мин, `state/applied.json`).
2. Имя `LK_API_PROVERKA` есть в `/opt/remlab-test/infra/test-env/compose.yml` — иначе из `stend.env` оно в контейнер не попадёт. Файл в /opt ставит лист Г1:
   `sudo bash ~/remlab-logs/T-20261222-z101-stend/sudo-g1-ustanovka.sh proba` (покажет, что разошлось), затем `… ustanovit`.
3. `APP_URL` стенда — адрес тест-сайта (не боевой), иначе ссылка тура уйдёт на боевой (Z177-n24). Проверка без печати значения:
   `sudo grep -c '^APP_URL=https://' /mnt/test-sreda/stend/stend.env` → `1`; адрес тест-сайта — `stend.sh ssylka` (печатает ссылку стенда).

## Включить
```
sudo -u remlab-test sh -c 'grep -q "^LK_API_PROVERKA=" /mnt/test-sreda/stend/stend.env || echo "LK_API_PROVERKA=1" >> /mnt/test-sreda/stend/stend.env'
sudo -u remlab-test /opt/remlab-test/infra/test-env/stend.sh obnovit app
```
Проверка: в кабинете тест-сайта (вход «Админ») есть пункт «Проверка API» и открывается `/lk/api-proverka`; на боевом сайте этих адресов нет (404).
Строка `stend.env` — не секрет (`1`), но файл 600 — не печатать его целиком.

## Откатить (страница пропадает)
```
sudo -u remlab-test sed -i 's/^LK_API_PROVERKA=.*/LK_API_PROVERKA=/' /mnt/test-sreda/stend/stend.env
sudo -u remlab-test /opt/remlab-test/infra/test-env/stend.sh obnovit app
```
Пустое значение = выключено (так же, как «не задано»); строку не удаляем — откат без `rm` и правки состава файла.

Г1: имя в списке «только на стенде» (`g1-isklyucheniya.json`, постоянное, с причиной) — красным не становится ни со строкой, ни без неё.
