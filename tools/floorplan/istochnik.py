#!/usr/bin/env python3
"""Источник ответа чтения у задания (Z195-Э2, допол. по слову владельца TG 611: «если настоящего чтения нет — не считается и не списывается»).

Воркер кладёт слово в тело `POST /api/trial/worker/result` (`readSource`); сервер по нему решает, списывать ли пакет партнёра:
  subscription | api | api_home_down («дом не отвечает → API») — настоящее чтение, списывается;
  record (повтор записи стенда, `TRIAL_POVTOR_ZAPISI`) | cache (лист уже читали, вызовов нет) — не чтение, резерв возвращается.
Список слов — тот же, что `contracts/trial.ts:READ_SOURCES` (тест сверяет). Только стандартная библиотека.
"""
from __future__ import annotations

VSE = ('subscription', 'api', 'api_home_down', 'record', 'cache')
NASTOYASHCHEE = ('subscription', 'api', 'api_home_down')


def opredelit(povtor: bool, vyzovov_api: int, perehod_avto: bool, chteniy_podpiski: int) -> str:
    """Запись главнее всего: стенд читает записанными ответами, денег и чтения нет. Дальше платное главнее подписки (было хоть одно обращение к шлюзу — это API;
    `perehod_avto` — ушли потому, что учётка подписки молчит). Ни одного вызова — кэш: настоящего чтения в этом задании не было."""
    if povtor:
        return 'record'
    if vyzovov_api > 0:
        return 'api_home_down' if perehod_avto else 'api'
    if chteniy_podpiski > 0:
        return 'subscription'
    return 'cache'


def telo_rezultata(body: dict, istochnik: str | None) -> dict:
    """Тело результата с `readSource`; None — поля нет (старое поведение, сервер спишет как раньше). Чужое слово — ошибка воркера, не молчаливое бесплатное чтение."""
    if istochnik is None:
        return dict(body)
    if istochnik not in VSE:
        raise ValueError(f'источник чтения {istochnik!r}: ждали одно из {VSE}')
    return {**body, 'readSource': istochnik}
