#!/usr/bin/env python3
"""Строка ВЛАДЕЛЬЦУ кодом, ботом машины, — мимо директора (24.12: у всей common сорвалась оплата подписки на 3 часа, директор той же учётки стоял вместе с ней и молчал).

Только для беды, которую директор сам услышать не может (вид `oplata`). Бот — токен из `~/.claude/channels/tg-*/.env` ТОЙ машины, где беда (сперва tg-remlab), не получилось —
бот pakardev. Токен никуда не печатается: curl молчит, ответ Telegram проверяется только на `"ok":true`. Текст — на stdin удалённого скрипта, не в аргументах."""
import os
import shlex
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
import puls  # noqa: E402

VLADELEC = 95903801                      # TG владельца (как в pamyat-noch)
KODY = {6: 'нет бота на машине', 7: 'Telegram не принял'}

SKRIPT = ('f="$HOME/.claude/channels/tg-remlab/.env"; [ -s "$f" ] || f=$(ls "$HOME"/.claude/channels/tg-*/.env 2>/dev/null | head -1); '
          't=$(sed -n "s/^TELEGRAM_BOT_TOKEN=//p" "$f" 2>/dev/null | tr -d \'"\'); [ -n "$t" ] || exit 6; m=$(cat); '
          f'curl -s -m 20 "https://api.telegram.org/bot$t/sendMessage" --data-urlencode "chat_id={VLADELEC}" --data-urlencode "text=$m" | grep -q \'"ok":true\' || exit 7')


def soobshchit(mashina, tekst, run=subprocess.run):
    """→ '' — отправлено, иначе причина. Сначала бот машины беды, потом бот pakardev."""
    prichiny = []
    for m in dict.fromkeys([mashina, 'pakardev']):
        try:
            r = run(puls.komanda(m, SKRIPT), input=tekst, capture_output=True, encoding='utf-8', errors='replace', timeout=60)
        except (KeyError, OSError, subprocess.SubprocessError) as e:
            prichiny.append(f'{m}: {type(e).__name__}')
            continue
        if r.returncode == 0:
            return ''
        prichiny.append(f'{m}: {KODY.get(r.returncode, "код %s" % r.returncode)}')
    return '; '.join(prichiny)[:300]
