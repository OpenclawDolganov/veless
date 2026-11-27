"""Автозаполнение погоды для «Ежедневного отчёта» по открытым источникам.

Место выполнения работ — Аэровокзальный комплекс «Аэропорт Горно-Алтайск»,
с. Майма (Республика Алтай). Координаты площадки берутся из настроек
(WEATHER_LAT / WEATHER_LON), по умолчанию — окрестности аэропорта/с. Майма.

Источник — Open-Meteo (https://open-meteo.com): открытый API без ключа и
регистрации. Поддерживается архив прошлых дат (date > today → archive-api),
что важно для дозаполнения отчётов за предыдущие смены.

Коды погоды WMO → короткое русское описание (умещается в поле weather, 32
символа). Температура min/max и ветер возвращаются отдельно — фронт может
сохранить их вместе с погодой.

Внешний вызов не должен ломать страницу: при любой ошибке fetch_returns None,
UI остаётся с ручным вводом.
"""
from __future__ import annotations

from datetime import date as _date, timedelta

import httpx

from ..config import settings

# WMO weather interpretation codes → краткое описание (по-русски)
WMO_RU = {
    0: "ясно",
    1: "преим. ясно", 2: "переменная облачность", 3: "пасмурно",
    45: "туман", 48: "изморозь",
    51: "морось", 53: "морось", 55: "морось сильная",
    56: "лед. морось", 57: "лед. морось",
    61: "дождь слабый", 63: "дождь", 65: "дождь сильный",
    66: "лед. дождь", 67: "лед. дождь сильный",
    71: "снег слабый", 73: "снег", 75: "снег сильный", 77: "снежная крупа",
    80: "ливень слабый", 81: "ливень", 82: "ливень сильный",
    85: "снег с дождём", 86: "снег сильный",
    95: "гроза", 96: "гроза с градом", 99: "гроза с градом",
}


def wmo_title(code: int | None) -> str | None:
    if code is None:
        return None
    return WMO_RU.get(int(code))


def _parse_day(s: str | None) -> _date:
    try:
        return _date.fromisoformat((s or "").strip())
    except ValueError:
        return _date.today()


def fetch_weather(day: str | None = None) -> dict | None:
    """Погода на объекте за дату `day` (ISO). None — если источник недоступен."""
    d = _parse_day(day)
    today = _date.today()
    lat = settings.weather_lat
    lon = settings.weather_lon
    base = "https://api.open-meteo.com/v1/forecast" if d > today - timedelta(days=7) \
        else "https://archive-api.open-meteo.com/v1/archive"
    params = {
        "latitude": lat,
        "longitude": lon,
        "start_date": d.isoformat(),
        "end_date": d.isoformat(),
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,wind_speed_10m_max",
        "timezone": settings.weather_timezone,
        "wind_speed_unit": "kmh",
    }
    try:
        r = httpx.get(base, params=params, timeout=settings.weather_timeout)
        r.raise_for_status()
        daily = (r.json() or {}).get("daily") or {}
        codes = daily.get("weather_code") or []
        tmax = daily.get("temperature_2m_max") or []
        tmin = daily.get("temperature_2m_min") or []
        wind = daily.get("wind_speed_10m_max") or []
        if not codes and not tmax:
            return None
        return {
            "date": d.isoformat(),
            "weather": wmo_title(codes[0] if codes else None),
            "temperature_min": tmin[0] if tmin else None,
            "temperature_max": tmax[0] if tmax else None,
            "wind": wind[0] if wind else None,
            "source": f"Open-Meteo · {settings.weather_place}",
            "place": settings.weather_place,
            "lat": lat, "lon": lon,
        }
    except (httpx.HTTPError, ValueError, TypeError, IndexError, KeyError):
        return None
