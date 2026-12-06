"""Mar del Plata weather fetcher using Open-Meteo API."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Dict, List, Optional

import requests

from .config import (
    HTTP_TIMEOUT_SECONDS,
    HTTP_USER_AGENT,
    MDP_LAT,
    MDP_LON,
    OPEN_METEO_URL,
    SPANISH_DAYS,
    TIMEZONE_NAME,
)

logger = logging.getLogger(__name__)

WMO_CODES_ES: Dict[int, str] = {
    0: "Cielo despejado",
    1: "Mayormente despejado",
    2: "Parcialmente nublado",
    3: "Nublado",
    45: "Neblina",
    48: "Niebla con escarcha",
    51: "Llovizna débil",
    53: "Llovizna moderada",
    55: "Llovizna intensa",
    56: "Llovizna helada leve",
    57: "Llovizna helada fuerte",
    61: "Lluvia débil",
    63: "Lluvia moderada",
    65: "Lluvia fuerte",
    66: "Lluvia helada leve",
    67: "Lluvia helada fuerte",
    71: "Nieve leve",
    73: "Nieve moderada",
    75: "Nieve intensa",
    77: "Granizo fino",
    80: "Chaparrones débiles",
    81: "Chaparrones moderados",
    82: "Chaparrones fuertes",
    85: "Chaparrones de nieve leves",
    86: "Chaparrones de nieve fuertes",
    95: "Tormenta eléctrica",
    96: "Tormenta con granizo leve",
    99: "Tormenta con granizo fuerte",
}

WMO_ICONS: Dict[int, str] = {
    0: "☀️",
    1: "🌤️",
    2: "⛅",
    3: "☁️",
    45: "🌫️",
    48: "🌫️",
    51: "🌦️",
    53: "🌦️",
    55: "🌧️",
    61: "🌧️",
    63: "🌧️",
    65: "🌧️",
    80: "🌦️",
    81: "🌧️",
    82: "⛈️",
    95: "⛈️",
    96: "⛈️",
    99: "⛈️",
}


def describe_wmo(code: Optional[int]) -> str:
    if code is None:
        return "Sin datos"
    return WMO_CODES_ES.get(int(code), "Condiciones variables")


def icon_wmo(code: Optional[int]) -> str:
    if code is None:
        return "🌤️"
    return WMO_ICONS.get(int(code), "🌤️")


def degrees_to_compass_es(deg: Optional[float]) -> str:
    if deg is None:
        return "variable"
    directions = [
        "Norte",
        "Noreste",
        "Este",
        "Sudeste",
        "Sur",
        "Sudoeste",
        "Oeste",
        "Noroeste",
    ]
    idx = int((float(deg) + 22.5) // 45) % 8
    return directions[idx]


def build_commute_tip(
    temp_min: Optional[float],
    temp_max: Optional[float],
    rain_prob: Optional[float],
    wind_gusts: Optional[float],
) -> str:
    tips: List[str] = []
    if rain_prob is not None and rain_prob >= 50:
        tips.append("llevá paraguas o piloto porque hay altas chances de lluvia")
    elif rain_prob is not None and rain_prob >= 30:
        tips.append("conviene tener paraguas a mano por si cae algún chaparrón")

    if wind_gusts is not None and wind_gusts >= 45:
        tips.append("ojo con las ráfagas fuertes en la costa, ideal una campera rompevientos")
    elif wind_gusts is not None and wind_gusts >= 30:
        tips.append("va a soplar viento moderado típico de Mar del Plata")

    if temp_min is not None and temp_min <= 10:
        tips.append("mañana fresca, salí con abrigo")
    elif temp_max is not None and temp_max >= 27:
        tips.append("tarde calurosa, ropa liviana y protector solar")
    elif temp_min is not None and temp_max is not None and (temp_max - temp_min) >= 10:
        tips.append("amplitud térmica marcada, vestite en capas tipo cebolla")

    if not tips:
        return "jornada agradable en La Feliz para salir cómodo"
    return "; ".join(tips)


def parse_weather_response(data: Dict[str, Any]) -> Dict[str, Any]:
    """Parse raw Open-Meteo JSON into a structured Mar del Plata weather summary."""
    current = data.get("current", {})
    daily = data.get("daily", {})
    hourly = data.get("hourly", {})

    def _first(seq: Any, idx: int = 0) -> Any:
        if isinstance(seq, list) and len(seq) > idx:
            return seq[idx]
        return None

    curr_code = current.get("weather_code")
    today_code = _first(daily.get("weather_code"), 0)
    tomorrow_code = _first(daily.get("weather_code"), 1)

    temp_min = _first(daily.get("temperature_2m_min"), 0)
    temp_max = _first(daily.get("temperature_2m_max"), 0)
    rain_prob = _first(daily.get("precipitation_probability_max"), 0)
    wind_max = _first(daily.get("wind_speed_10m_max"), 0)
    wind_gusts = _first(daily.get("wind_gusts_10m_max"), 0)
    sunrise_raw = _first(daily.get("sunrise"), 0) or ""
    sunset_raw = _first(daily.get("sunset"), 0) or ""

    # Extract key hourly checkpoints for today (08:00, 13:00, 18:00, 21:00)
    hourly_slots: List[Dict[str, Any]] = []
    times = hourly.get("time", []) or []
    temps = hourly.get("temperature_2m", []) or []
    probs = hourly.get("precipitation_probability", []) or []
    codes = hourly.get("weather_code", []) or []
    winds = hourly.get("wind_speed_10m", []) or []
    today_date = _first(daily.get("time"), 0) or (times[0][:10] if times else "")

    target_hours = {"08:00": "Mañana (8:00)", "13:00": "Mediodía (13:00)", "18:00": "Tarde (18:00)", "21:00": "Noche (21:00)"}
    for i, ts in enumerate(times):
        if today_date and not ts.startswith(today_date):
            continue
        hhmm = ts[11:16] if len(ts) >= 16 else ""
        if hhmm in target_hours:
            hourly_slots.append(
                {
                    "hour": hhmm,
                    "label": target_hours[hhmm],
                    "temp": temps[i] if i < len(temps) else None,
                    "rain_prob": probs[i] if i < len(probs) else None,
                    "condition": describe_wmo(codes[i] if i < len(codes) else None),
                    "icon": icon_wmo(codes[i] if i < len(codes) else None),
                    "wind_kmh": winds[i] if i < len(winds) else None,
                }
            )

    daily_times = daily.get("time", []) or []
    upcoming_days: List[Dict[str, Any]] = []
    for day_idx in range(1, min(len(daily_times), 5)):
        d_str = str(daily_times[day_idx])
        try:
            d_obj = datetime.strptime(d_str[:10], "%Y-%m-%d")
            day_label = SPANISH_DAYS[d_obj.weekday()].capitalize()
        except Exception:
            day_label = d_str
        d_code = _first(daily.get("weather_code"), day_idx)
        upcoming_days.append(
            {
                "date": d_str,
                "day_name": day_label,
                "condition": describe_wmo(d_code),
                "icon": icon_wmo(d_code),
                "temp_min": _first(daily.get("temperature_2m_min"), day_idx),
                "temp_max": _first(daily.get("temperature_2m_max"), day_idx),
                "rain_prob_max": _first(daily.get("precipitation_probability_max"), day_idx),
                "wind_max_kmh": _first(daily.get("wind_speed_10m_max"), day_idx),
            }
        )

    return {
        "available": True,
        "city": "Mar del Plata",
        "current_temp": current.get("temperature_2m"),
        "apparent_temp": current.get("apparent_temperature"),
        "humidity": current.get("relative_humidity_2m"),
        "wind_kmh": current.get("wind_speed_10m"),
        "wind_dir": degrees_to_compass_es(current.get("wind_direction_10m")),
        "current_condition": describe_wmo(curr_code),
        "current_icon": icon_wmo(curr_code),
        "today_date": today_date,
        "today_condition": describe_wmo(today_code),
        "today_icon": icon_wmo(today_code),
        "temp_min": temp_min,
        "temp_max": temp_max,
        "rain_prob_max": rain_prob,
        "rain_mm": _first(daily.get("precipitation_sum"), 0),
        "wind_max_kmh": wind_max,
        "wind_gusts_kmh": wind_gusts,
        "uv_max": _first(daily.get("uv_index_max"), 0),
        "sunrise": sunrise_raw[11:16] if len(sunrise_raw) >= 16 else sunrise_raw,
        "sunset": sunset_raw[11:16] if len(sunset_raw) >= 16 else sunset_raw,
        "hourly": hourly_slots,
        "tomorrow": {
            "condition": describe_wmo(tomorrow_code),
            "icon": icon_wmo(tomorrow_code),
            "temp_min": _first(daily.get("temperature_2m_min"), 1),
            "temp_max": _first(daily.get("temperature_2m_max"), 1),
            "rain_prob_max": _first(daily.get("precipitation_probability_max"), 1),
        },
        "upcoming_days": upcoming_days,
        "commute_tip": build_commute_tip(temp_min, temp_max, rain_prob, wind_gusts),
    }


def fetch_weather() -> Dict[str, Any]:
    """Fetch current & 5-day forecast weather for Mar del Plata from Open-Meteo."""
    params = {
        "latitude": MDP_LAT,
        "longitude": MDP_LON,
        "timezone": TIMEZONE_NAME,
        "forecast_days": 5,
        "current": ",".join(
            [
                "temperature_2m",
                "apparent_temperature",
                "relative_humidity_2m",
                "precipitation",
                "weather_code",
                "wind_speed_10m",
                "wind_direction_10m",
            ]
        ),
        "hourly": ",".join(
            [
                "temperature_2m",
                "precipitation_probability",
                "weather_code",
                "wind_speed_10m",
            ]
        ),
        "daily": ",".join(
            [
                "weather_code",
                "temperature_2m_max",
                "temperature_2m_min",
                "precipitation_probability_max",
                "precipitation_sum",
                "wind_speed_10m_max",
                "wind_gusts_10m_max",
                "sunrise",
                "sunset",
                "uv_index_max",
            ]
        ),
    }

    try:
        resp = requests.get(
            OPEN_METEO_URL,
            params=params,
            headers={"User-Agent": HTTP_USER_AGENT},
            timeout=HTTP_TIMEOUT_SECONDS,
        )
        resp.raise_for_status()
        parsed = parse_weather_response(resp.json())
        logger.info(
            "Clima MDQ obtenido: %s°C (%s), mín %s°C / máx %s°C, lluvia %s%% (%d días extendido)",
            parsed.get("current_temp"),
            parsed.get("today_condition"),
            parsed.get("temp_min"),
            parsed.get("temp_max"),
            parsed.get("rain_prob_max"),
            len(parsed.get("upcoming_days", [])),
        )
        return parsed
    except Exception as exc:
        logger.warning("No se pudo obtener el clima desde Open-Meteo: %s", exc)
        return {
            "available": False,
            "city": "Mar del Plata",
            "current_temp": None,
            "apparent_temp": None,
            "humidity": None,
            "wind_kmh": None,
            "wind_dir": "variable",
            "current_condition": "Sin datos en este momento",
            "current_icon": "🌤️",
            "today_condition": "Sin datos en este momento",
            "today_icon": "🌤️",
            "temp_min": None,
            "temp_max": None,
            "rain_prob_max": None,
            "rain_mm": None,
            "wind_max_kmh": None,
            "wind_gusts_kmh": None,
            "uv_max": None,
            "sunrise": "",
            "sunset": "",
            "hourly": [],
            "tomorrow": {},
            "upcoming_days": [],
            "commute_tip": "revisá el cielo antes de salir por la costa",
        }


def format_weather_for_prompt(weather: Dict[str, Any]) -> str:
    """Format weather dictionary as concise briefing text for the LLM prompt."""
    if not weather.get("available"):
        return "Clima Mar del Plata: datos temporalmente no disponibles."

    lines = [
        f"Ciudad: Mar del Plata (lat {MDP_LAT}, lon {MDP_LON})",
        (
            f"Ahora: {weather.get('current_temp')}°C (sensación {weather.get('apparent_temp')}°C), "
            f"{weather.get('current_condition')}, humedad {weather.get('humidity')}%, "
            f"viento {weather.get('wind_kmh')} km/h del {weather.get('wind_dir')}."
        ),
        (
            f"Pronóstico hoy: {weather.get('today_condition')}, mínima {weather.get('temp_min')}°C, "
            f"máxima {weather.get('temp_max')}°C, probabilidad máxima de lluvia {weather.get('rain_prob_max')}%, "
            f"viento máximo {weather.get('wind_max_kmh')} km/h (ráfagas de hasta {weather.get('wind_gusts_kmh')} km/h). "
            f"Amanecer {weather.get('sunrise')} / atardecer {weather.get('sunset')}."
        ),
    ]
    if weather.get("hourly"):
        slots = [
            f"{s['label']}: {s['temp']}°C, {s['condition']}, lluvia {s['rain_prob']}%"
            for s in weather["hourly"]
        ]
        lines.append("Evolución del día: " + " | ".join(slots))
    upcoming = weather.get("upcoming_days") or []
    if upcoming:
        up_parts = [
            f"{d['day_name']}: {d['condition']}, mín {d['temp_min']}°C / máx {d['temp_max']}°C, lluvia {d['rain_prob_max']}%"
            for d in upcoming
        ]
        lines.append("Pronóstico próximos días: " + " | ".join(up_parts))
    else:
        tmr = weather.get("tomorrow") or {}
        if tmr.get("temp_max") is not None:
            lines.append(
                f"Anticipo mañana: {tmr.get('condition')}, mínima {tmr.get('temp_min')}°C / máxima {tmr.get('temp_max')}°C, "
                f"lluvia {tmr.get('rain_prob_max')}%."
            )
    lines.append(f"Consejo práctico para salir a las 8: {weather.get('commute_tip')}.")
    return "\n".join(lines)
