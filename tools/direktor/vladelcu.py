#!/usr/bin/env python3
"""Строка ВЛАДЕЛЬЦУ кодом, ботом машины, — мимо директора (24.12: у всей common сорвалась оплата подписки на 3 часа, директор той же учётки стоял вместе с ней и молчал).

Только для беды, которую директор сам услышать не может (вид `oplata`). Бот — токен из `~/.claude/channels/tg-*/.env` ТОЙ машины, где беда (сперва tg-remlab), не получилось —
бот pakardev. Токен никуда не печатается и не попадает в аргументы ни одного процесса (Astra, п.5: раньше `curl …/bot$t/…` виден в `ps`): адрес с токеном — в файл настроек curl (0600, во временной папке,
удаляется при любом выходе), текст — тоже файлом; ответ Telegram проверяется только на `"ok":true`. Текст приходит на stdin удалённого скрипта, не в аргументах.
Запасной бот (pakardev) — только если первый ЗАВЕДОМО не доставил (нет бота / Telegram ответил отказом); ответ не пришёл (таймаут, обрыв) — доставка неизвестна, дубль хуже паузы: код 8, повтор — на следующем проходе тем же ботом."""
import os
import shlex
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import puls  # noqa: E402

VLADELEC = 95903801                      # TG владельца (как в pamyat-noch)
KODY = {6: 'нет бота на машине', 7: 'Telegram не принял', 8: 'ответ Telegram не получен (доставка неизвестна)'}
ZAPASNOJ_PO_KODAM = (6, 7)               # только эти отказы заведомо «не доставлено»

def skript(chat=VLADELEC, tiho=False):
    """Удалённый скрипт отправки. chat — кому (по умолчанию личка владельца; группа — её chat_id, Z3963: строка авто-Астры в Общее);
    tiho — без звука (ночью не будить). chat проходит через int(): в скрипт попадает только число."""
    zvuk = ' --data-urlencode "disable_notification=true"' if tiho else ''
    return ('f="$HOME/.claude/channels/tg-remlab/.env"; [ -s "$f" ] || f=$(ls "$HOME"/.claude/channels/tg-*/.env 2>/dev/null | head -1); '
            't=$(sed -n "s/^TELEGRAM_BOT_TOKEN=//p" "$f" 2>/dev/null | tr -d \'"\'); [ -n "$t" ] || exit 6; '
            'umask 077; td=$(mktemp -d) || exit 8; trap \'rm -rf "$td"\' EXIT; cat > "$td/t"; '
            'printf \'url = "https://api.telegram.org/bot%s/sendMessage"\\n\' "$t" > "$td/c"; '
            f'o=$(curl -s -m 20 -K "$td/c" --data-urlencode "chat_id={int(chat)}"{zvuk} --data-urlencode "text@$td/t") || exit 8; '
            'case "$o" in *\'"ok":true\'*) ;; *) exit 7;; esac')


SKRIPT = skript()


def soobshchit(mashina, tekst, run=subprocess.run, chat=VLADELEC, tiho=False):
    """→ '' — отправлено, иначе причина. Сначала бот машины беды, потом бот pakardev."""
    prichiny = []
    sh = skript(chat, tiho)
    for m in dict.fromkeys([mashina, 'pakardev']):
        try:
            r = run(puls.komanda(m, sh), input=tekst, capture_output=True, encoding='utf-8', errors='replace', timeout=60)
        except (KeyError, OSError, subprocess.SubprocessError) as e:
            prichiny.append(f'{m}: {type(e).__name__}')
            continue
        if r.returncode == 0:
            return ''
        prichiny.append(f'{m}: {KODY.get(r.returncode, "код %s" % r.returncode)}')
        if r.returncode not in ZAPASNOJ_PO_KODAM:                                  # доставка неизвестна — второй бот мог бы прислать дубль
            break
    return '; '.join(prichiny)[:300]
