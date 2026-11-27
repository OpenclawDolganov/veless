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


# Часовые окна смен (местное время площадки, weather_timezone):
#   день  — 08:00…20:00, ночь — 20:00…08:00 следующих суток.
# По окну считаются мин/макс температура и максимальный ветер, а «осадки»
# (weather_code) берутся из самого «мокрого» часа смены.
SHIFT_HOURS = {
    "day": list(range(8, 20)),
    "night": list(range(20, 24)) + list(range(0, 8)),
}


def _worst_code(codes: list) -> int | None:
    """Самый «существенный» код погоды смены: осадки/гроза важнее облачности."""
    def rank(c: int) -> tuple:
        try:
            c = int(c)
        except (TypeError, ValueError):
            return (-1, -1)
        if c >= 95:                       # гроза с градом / гроза
            return (3, c)
        if c in (56, 57, 66, 67, 77) or 80 <= c <= 86:   # ледяные / ливневые / снег с дождём
            return (2, c)
        if 51 <= c <= 75:                 # морось, дождь, снег
            return (2, c)
        if c in (45, 48):                 # туман, изморозь
            return (1, c)
        return (0, c)                     # облачность
    ranked = [rank(c) for c in codes if c is not None]
    if not ranked:
        return None
    return max(ranked)[1]


def fetch_weather(day: str | None = None, shift: str = "day") -> dict | None:
    """Погода на объекте за дату `day` (ISO) для смены `shift` (day|night).

    Температура и ветер зависят от времени смены (день/ночь) и даты смены:
    берётся почасовой прогноз/архив Open-Meteo за часы соответствующей смены.
    None — если источник недоступен.
    """
    d = _parse_day(day)
    today = _date.today()
    lat = settings.weather_lat
    lon = settings.weather_lon
    recent = d > today - timedelta(days=7)
    base = "https://api.open-meteo.com/v1/forecast" if recent \
        else "https://archive-api.open-meteo.com/v1/archive"
    hours = SHIFT_HOURS.get(shift if shift in SHIFT_HOURS else "day", SHIFT_HOURS["day"])
    params = {
        "latitude": lat,
        "longitude": lon,
        "start_date": d.isoformat(),
        "end_date": (d + timedelta(days=1)).isoformat(),
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,wind_speed_10m_max",
        "hourly": "temperature_2m,weather_code,wind_speed_10m",
        "timezone": settings.weather_timezone,
        "wind_speed_unit": "kmh",
    }
    try:
        r = httpx.get(base, params=params, timeout=settings.weather_timeout)
        r.raise_for_status()
        payload = r.json() or {}
        daily = payload.get("daily") or {}
        hourly = payload.get("hourly") or {}
        htime = hourly.get("time") or []
        # почасовые данные ночной смены переходят за полночь — берём следующие сутки
        day_iso = (d + timedelta(days=1)).isoformat() if shift == "night" else d.isoformat()
        tvals, cvals, wvals = [], [], []
        for i, ts in enumerate(htime):
            try:
                hh = int(str(ts)[11:13])
            except (TypeError, ValueError):
                continue
            if not str(ts).startswith(day_iso) or hh not in hours:
                continue
            t = (hourly.get("temperature_2m") or [])
            c = (hourly.get("weather_code") or [])
            w = (hourly.get("wind_speed_10m") or [])
            if i < len(t) and t[i] is not None:
                tvals.append(float(t[i]))
            if i < len(c) and c[i] is not None:
                cvals.append(int(c[i]))
            if i < len(w) and w[i] is not None:
                wvals.append(float(w[i]))

        codes = daily.get("weather_code") or []
        tmax_d = daily.get("temperature_2m_max") or []
        tmin_d = daily.get("temperature_2m_min") or []
        wind_d = daily.get("wind_speed_10m_max") or []

        if tvals:
            tmin = round(min(tvals), 1)
            tmax = round(max(tvals), 1)
        else:  # фолбэк на суточные значения, если почасовых данных нет
            tmin = tmin_d[0] if tmin_d else None
            tmax = tmax_d[0] if tmax_d else None
        wind = round(max(wvals), 1) if wvals else (wind_d[0] if wind_d else None)
        code = _worst_code(cvals) if cvals else (codes[0] if codes else None)

        if code is None and tmax is None and tmin is None:
            return None
        return {
            "date": d.isoformat(),
            "shift": shift,
            "weather": wmo_title(code),
            "temperature_min": tmin,
            "temperature_max": tmax,
            "wind": wind,
            "source": f"Open-Meteo · {settings.weather_place}",
            "place": settings.weather_place,
            "lat": lat, "lon": lon,
        }
    except (httpx.HTTPError, ValueError, TypeError, IndexError, KeyError):
        return None
