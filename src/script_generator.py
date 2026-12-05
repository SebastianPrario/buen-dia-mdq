"""Daily Rioplatense podcast script generator using Gemini API."""

from __future__ import annotations

import json
import logging
import os
import re
from datetime import datetime
from typing import Any, Dict, List, Optional

import requests

from .config import (
    CATEGORY_LABELS,
    GEMINI_GENERATE_ENDPOINT,
    GEMINI_SCRIPT_MODELS,
    SPANISH_DAYS,
    SPANISH_MONTHS,
)
from .dollar import format_dollar_for_prompt
from .news import format_news_for_prompt
from .weather import format_weather_for_prompt

logger = logging.getLogger(__name__)

SPEAKER_PREFIX_RE = re.compile(r"^\s*(sof[ií]a|mart[ií]n)\s*[:\-–—]\s*", re.IGNORECASE)
BRACKET_CUE_RE = re.compile(r"\[[^\]]{1,60}\]|\([^)]{1,40}\)")
MARKDOWN_RE = re.compile(r"[*_`#]+")
URL_RE = re.compile(r"https?://\S+")
MULTI_WS_RE = re.compile(r"\s+")

DEFAULT_STYLES = {
    "Sofia": (
        "Warm, lively Argentine Rioplatense female morning radio host, "
        "natural conversational pace, clear friendly articulation"
    ),
    "Martin": (
        "Relaxed, charismatic Argentine Rioplatense male co-host, "
        "conversational morning banter, clear warm voice"
    ),
}

BLOCK_SPEC = [
    (1, "Apertura, Clima en MDQ y Dólar", 300),
    (2, "Mar del Plata al día", 380),
    (3, "Panorama Nacional", 360),
    (4, "Economía y Bolsillo", 300),
    (5, "Tech e Inteligencia Artificial", 280),
    (6, "Deportes, Espectáculos y Cierre", 280),
]


def format_spanish_date(dt: datetime) -> str:
    day_name = SPANISH_DAYS[dt.weekday()]
    month_name = SPANISH_MONTHS[dt.month]
    return f"{day_name} {dt.day} de {month_name} de {dt.year}"


def sanitize_spoken_text(text: str) -> str:
    """Clean text so Gemini 3.8 TTS / edge-tts reads only natural spoken words."""
    cleaned = str(text or "").strip()
    cleaned = SPEAKER_PREFIX_RE.sub("", cleaned)
    cleaned = URL_RE.sub("", cleaned)
    cleaned = BRACKET_CUE_RE.sub("", cleaned)
    cleaned = MARKDOWN_RE.sub("", cleaned)
    cleaned = cleaned.replace("—", ", ").replace("–", ", ")
    # Normalize common symbols that TTS engines sometimes misread
    cleaned = re.sub(r"(\d+)\s*°\s*C\b", r"\1 grados", cleaned)
    cleaned = re.sub(r"(\d+)\s*%", r"\1 por ciento", cleaned)
    cleaned = re.sub(r"\bkm/h\b", "kilómetros por hora", cleaned, flags=re.IGNORECASE)
    cleaned = MULTI_WS_RE.sub(" ", cleaned).strip()
    return cleaned


def normalize_speaker(raw: str) -> str:
    val = str(raw or "").strip().lower()
    if val.startswith("mar") or val == "charon" or val == "speaker_2":
        return "Martin"
    return "Sofia"


def ensure_rioplatense_style(speaker: str, style: Optional[str]) -> str:
    raw = str(style or "").strip()
    if not raw:
        return DEFAULT_STYLES[speaker]
    if "rioplatense" not in raw.lower() and "argentin" not in raw.lower():
        return f"Argentine Rioplatense accent, {raw}"
    return raw


def count_script_words(script: Dict[str, Any]) -> int:
    total = 0
    for block in script.get("blocks", []):
        for turn in block.get("turns", []):
            total += len(str(turn.get("text", "")).split())
    return total


def build_prompt(
    dt_local: datetime,
    weather: Dict[str, Any],
    dollar: Dict[str, Any],
    news: Dict[str, List[Dict[str, Any]]],
) -> str:
    date_label = format_spanish_date(dt_local)
    weather_txt = format_weather_for_prompt(weather)
    dollar_txt = format_dollar_for_prompt(dollar)
    news_txt = format_news_for_prompt(news)

    block_lines = "\n".join(
        f"  - Bloque {bid}: {btitle} (objetivo ~{words} palabras, 6 a 10 turnos ida y vuelta)"
        for bid, btitle, words in BLOCK_SPEC
    )

    return f"""Sos el productor y guionista jefe de "Buen Día MDQ", el podcast diario de noticias para escuchar a las 8:00 AM en iPhone y CarPlay en Mar del Plata, Argentina.

Fecha del episodio: {date_label} (edición matutina para salir a las 8:00 AM en Mar del Plata).

DATOS REALES DE HOY (usá EXCLUSIVAMENTE esta información, NO inventes noticias ni números):

--- CLIMA MAR DEL PLATA ---
{weather_txt}

--- DÓLAR ARGENTINA ---
{dollar_txt}

--- NOTICIAS VERIFICADAS (ÚLTIMAS 30 HORAS) ---
{news_txt}

REQUISITOS DEL GUION:
1. Dos conductores con excelente química:
   - "Sofia": conductora cálida, ágil y periodística, marca el ritmo del programa.
   - "Martin": co-conductor relajado, ocurrente y claro, aporta contexto, mirada práctica y humor medido.
2. Español rioplatense 100% natural y auténtico (voseo real: vos, tenés, podés, mirá, arrancamos, che, la Feliz, la costa, el café o el mate en el auto), sin caer en exageraciones caricaturescas.
3. Extensión objetivo: ~1900 palabras en total (entre 1700 y 2150 palabras), equivalente a 10 a 14 minutos de audio fluido.
4. Estructura obligatoria de EXACTAMENTE 6 bloques:
{block_lines}
5. Diálogo ágil: turnos naturales de 1 a 4 oraciones; alterná constantemente entre Sofia y Martin con preguntas breves, reacciones reales y transiciones suaves.
6. REGLAS CRÍTICAS PARA SÍNTESIS DE VOZ (TTS):
   - El campo "text" de cada turno se lee LITERALMENTE en voz alta.
   - NUNCA pongas el nombre del hablante dentro de "text" (NO escribas "Sofía:" ni "Martín:").
   - NUNCA pongas acotaciones entre corchetes o paréntesis como [risas], (pausa), [música].
   - NUNCA pongas markdown (sin asteriscos, guiones de lista, hashtags ni URLs).
   - Escribí números, porcentajes y unidades de forma fluida para locución ("veintidós grados" o "22 grados", "por ciento", "kilómetros por hora", "dólar MEP", "dólar CCL").
   - Toda indicación de tono, emoción o ritmo va EXCLUSIVAMENTE en el campo "style" de cada turno (en inglés breve, siempre especificando acento argentino rioplatense, por ejemplo: "Warm, upbeat Argentine Rioplatense accent, smiling morning radio energy").
7. NUNCA digas ni menciones la fuente, el diario, el portal, el medio ni la API al dar las noticias, el clima o el dólar (PROHIBIDO decir "según 0223", "contaba La Capital", "en Infobae", "Clarín", "La Nación", "Qué Digital", "El Marplatense", "Ahora Mar del Plata", "según los medios", etc.). Contá las noticias y los datos directamente, con naturalidad.
8. No tomes postura partidaria militante: tono equilibrado, informativo, ameno y útil para arrancar el día manejando.

DEVOLVÉ ÚNICAMENTE UN OBJETO JSON VÁLIDO con esta estructura exacta:
{{
  "episode_title": "Buen Día MDQ — <Día y fecha corta>: <gancho breve de 5-9 palabras>",
  "episode_summary": "Resumen atractivo de 2 a 3 oraciones para Apple Podcasts y CarPlay con los temas clave del día.",
  "highlights": [
    {{"category": "Mar del Plata", "headline": "Titular breve", "summary": "Una oración concreta"}},
    {{"category": "Nacionales", "headline": "Titular breve", "summary": "Una oración concreta"}},
    {{"category": "Economía", "headline": "Titular breve", "summary": "Una oración concreta"}},
    {{"category": "Tech e IA", "headline": "Titular breve", "summary": "Una oración concreta"}},
    {{"category": "Deportes y Espectáculos", "headline": "Titular breve", "summary": "Una oración concreta"}}
  ],
  "blocks": [
    {{
      "id": 1,
      "title": "Apertura, Clima en MDQ y Dólar",
      "turns": [
        {{
          "speaker": "Sofia",
          "style": "Warm, energetic Argentine Rioplatense accent, friendly morning radio opener",
          "text": "..."
        }},
        {{
          "speaker": "Martin",
          "style": "Relaxed, cheerful Argentine Rioplatense accent, natural conversational banter",
          "text": "..."
        }}
      ]
    }}
  ]
}}
"""


def _extract_json_text(raw_text: str) -> str:
    text = raw_text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        return text[start : end + 1]
    return text


def validate_and_normalize_script(raw_script: Dict[str, Any], dt_local: datetime) -> Dict[str, Any]:
    """Validate and sanitize Gemini JSON output into canonical podcast script structure."""
    date_label = format_spanish_date(dt_local)
    title = str(raw_script.get("episode_title") or "").strip()
    if not title:
        title = f"Buen Día MDQ — {date_label.capitalize()}"

    summary = str(raw_script.get("episode_summary") or "").strip()
    if not summary:
        summary = (
            f"Resumen diario de Mar del Plata del {date_label}: clima en La Feliz, "
            "cotización del dólar y las principales noticias del día."
        )

    raw_blocks = raw_script.get("blocks")
    if not isinstance(raw_blocks, list) or len(raw_blocks) < 1:
        raise ValueError("El JSON del guion no contiene bloques válidos.")

    normalized_blocks: List[Dict[str, Any]] = []
    for idx, blk in enumerate(raw_blocks, start=1):
        default_title = BLOCK_SPEC[idx - 1][1] if idx <= len(BLOCK_SPEC) else f"Bloque {idx}"
        b_title = str(blk.get("title") or default_title).strip()
        raw_turns = blk.get("turns") or []
        turns: List[Dict[str, str]] = []
        for t in raw_turns:
            text = sanitize_spoken_text(t.get("text", ""))
            if not text:
                continue
            speaker = normalize_speaker(t.get("speaker", "Sofia"))
            style = ensure_rioplatense_style(speaker, t.get("style"))
            turns.append({"speaker": speaker, "style": style, "text": text})
        if turns:
            normalized_blocks.append(
                {
                    "id": idx,
                    "title": b_title,
                    "turns": turns,
                }
            )

    if not normalized_blocks:
        raise ValueError("El guion normalizado no contiene turnos hablados.")

    highlights = []
    for h in raw_script.get("highlights") or []:
        if isinstance(h, dict) and h.get("headline"):
            highlights.append(
                {
                    "category": str(h.get("category") or "Actualidad").strip(),
                    "headline": str(h.get("headline") or "").strip(),
                    "summary": str(h.get("summary") or "").strip(),
                }
            )

    result = {
        "episode_title": title,
        "episode_summary": summary,
        "highlights": highlights[:8],
        "blocks": normalized_blocks,
    }
    result["word_count"] = count_script_words(result)
    return result


def call_gemini_script(model: str, prompt: str, api_key: str) -> Dict[str, Any]:
    url = GEMINI_GENERATE_ENDPOINT.format(model=model)
    payload = {
        "contents": [
            {
                "role": "user",
                "parts": [{"text": prompt}],
            }
        ],
        "generationConfig": {
            "temperature": 0.75,
            "topP": 0.92,
            "maxOutputTokens": 8192,
            "responseMimeType": "application/json",
        },
    }
    resp = requests.post(
        url,
        headers={
            "x-goog-api-key": api_key,
            "Content-Type": "application/json",
        },
        json=payload,
        timeout=180,
    )
    resp.raise_for_status()
    body = resp.json()

    candidates = body.get("candidates") or []
    if not candidates:
        raise RuntimeError(f"Respuesta vacía de {model}: {body}")

    parts = (candidates[0].get("content") or {}).get("parts") or []
    text_chunks = [p.get("text", "") for p in parts if isinstance(p, dict) and p.get("text")]
    raw_text = "\n".join(text_chunks).strip()
    if not raw_text:
        raise RuntimeError(f"Sin texto en candidates de {model}")

    json_str = _extract_json_text(raw_text)
    return json.loads(json_str)


def build_fallback_script(
    dt_local: datetime,
    weather: Dict[str, Any],
    dollar: Dict[str, Any],
    news: Dict[str, List[Dict[str, Any]]],
) -> Dict[str, Any]:
    """Deterministic fallback script if Gemini API is unavailable or key is unset."""
    date_label = format_spanish_date(dt_local)

    # Block 1: Weather & Dollar
    if weather.get("available"):
        clima_line = (
            f"En Mar del Plata arrancamos con {weather.get('current_temp')} grados y "
            f"{str(weather.get('current_condition', '')).lower()}. "
            f"Para hoy se espera una mínima de {weather.get('temp_min')} grados, "
            f"una máxima de {weather.get('temp_max')} grados y {weather.get('rain_prob_max')} por ciento "
            f"de probabilidad de lluvia. Consejo para salir a las ocho: {weather.get('commute_tip')}."
        )
    else:
        clima_line = (
            "Hoy el servicio meteorológico estuvo remolón para actualizar, "
            "así que te recomendamos mirar el cielo costero y llevar un abrigo liviano por las dudas."
        )

    if dollar.get("available"):
        q_parts = [f"{q['nombre']} a {q['venta_fmt']} para la venta" for q in dollar.get("quotes", [])]
        dolar_line = "En el tablero cambiario arrancamos con " + ", ".join(q_parts) + "."
    else:
        dolar_line = "Las cotizaciones del dólar todavía no actualizaron en el arranque de esta mañana."

    blocks: List[Dict[str, Any]] = [
        {
            "id": 1,
            "title": "Apertura, Clima en MDQ y Dólar",
            "turns": [
                {
                    "speaker": "Sofia",
                    "style": DEFAULT_STYLES["Sofia"],
                    "text": (
                        f"¡Buen día Mar del Plata! Arrancamos una nueva edición de Buen Día MDQ "
                        f"este {date_label}. Ya sea que estés preparando el mate o saliendo en el auto a las ocho, "
                        "te acompañamos con todo lo que necesitás saber hoy."
                    ),
                },
                {
                    "speaker": "Martin",
                    "style": DEFAULT_STYLES["Martin"],
                    "text": f"¡Buen día Sofi y buen día a toda La Feliz! Vamos directo al clima: {clima_line}",
                },
                {
                    "speaker": "Sofia",
                    "style": DEFAULT_STYLES["Sofia"],
                    "text": f"Perfecto para saber cómo salir vestido. ¿Y cómo arrancan los dólares hoy, Martín? {dolar_line}",
                },
            ],
        }
    ]

    cat_order = [
        (2, "locales_mdp", "Mar del Plata al día"),
        (3, "nacionales", "Panorama Nacional"),
        (4, "economia", "Economía y Bolsillo"),
        (5, "tech_ia", "Tech e Inteligencia Artificial"),
        (6, "deportes_espectaculos", "Deportes, Espectáculos y Cierre"),
    ]

    highlights: List[Dict[str, str]] = []
    for bid, cat_key, block_title in cat_order:
        items = news.get(cat_key, [])[:4]
        turns: List[Dict[str, str]] = []
        if not items:
            turns.append(
                {
                    "speaker": "Sofia",
                    "style": DEFAULT_STYLES["Sofia"],
                    "text": f"En {block_title} hoy arrancamos con una mañana tranquila sin grandes novedades de último momento.",
                }
            )
            turns.append(
                {
                    "speaker": "Martin",
                    "style": DEFAULT_STYLES["Martin"],
                    "text": "Seguimos atentos por si surge algo relevante durante la jornada.",
                }
            )
        else:
            for idx, item in enumerate(items):
                speaker = "Sofia" if idx % 2 == 0 else "Martin"
                summary_text = f" {item['summary']}" if item.get("summary") else ""
                turns.append(
                    {
                        "speaker": speaker,
                        "style": DEFAULT_STYLES[speaker],
                        "text": sanitize_spoken_text(
                            f"{item['title']}.{summary_text}"
                        ),
                    }
                )
            highlights.append(
                {
                    "category": CATEGORY_LABELS.get(cat_key, block_title),
                    "headline": items[0]["title"],
                    "summary": items[0].get("summary") or items[0]["title"],
                }
            )

        if bid == 6:
            turns.append(
                {
                    "speaker": "Sofia",
                    "style": DEFAULT_STYLES["Sofia"],
                    "text": (
                        "Y así llegamos al final de Buen Día MDQ. Te deseamos un excelente día "
                        "en Mar del Plata y nos volvemos a encontrar mañana bien temprano."
                    ),
                }
            )
            turns.append(
                {
                    "speaker": "Martin",
                    "style": DEFAULT_STYLES["Martin"],
                    "text": "¡Que tengas una gran jornada! Manejá tranquilo y hasta mañana.",
                }
            )

        blocks.append({"id": bid, "title": block_title, "turns": turns})

    script = {
        "episode_title": f"Buen Día MDQ — {date_label.capitalize()}",
        "episode_summary": (
            f"Resumen informativo de Mar del Plata del {date_label}: clima en La Feliz, "
            "dólar y principales noticias locales, nacionales, de economía, tecnología y deportes."
        ),
        "highlights": highlights,
        "blocks": blocks,
        "model_used": "fallback-template",
    }
    script["word_count"] = count_script_words(script)
    return script


def generate_script(
    dt_local: datetime,
    weather: Dict[str, Any],
    dollar: Dict[str, Any],
    news: Dict[str, List[Dict[str, Any]]],
    api_key: Optional[str] = None,
) -> Dict[str, Any]:
    """Generate the 6-block Rioplatense script trying gemini-3.5-flash-lite then gemini-3.8-flash."""
    api_key = (api_key or os.environ.get("GEMINI_API_KEY") or "").strip()
    if not api_key:
        logger.warning("GEMINI_API_KEY no configurada; usando guion de respaldo local.")
        return build_fallback_script(dt_local, weather, dollar, news)

    prompt = build_prompt(dt_local, weather, dollar, news)
    best_script: Optional[Dict[str, Any]] = None

    for model in GEMINI_SCRIPT_MODELS:
        try:
            logger.info("Generando guion con Gemini (%s)...", model)
            raw = call_gemini_script(model, prompt, api_key)
            normalized = validate_and_normalize_script(raw, dt_local)
            normalized["model_used"] = model
            wc = normalized["word_count"]
            logger.info(
                "Guion generado con %s: %d bloques, %d palabras",
                model,
                len(normalized["blocks"]),
                wc,
            )
            if wc >= 1100 and len(normalized["blocks"]) >= 6:
                return normalized
            logger.warning(
                "Guion de %s quedó corto (%d palabras, %d bloques); probando siguiente modelo.",
                model,
                wc,
                len(normalized["blocks"]),
            )
            if best_script is None or wc > best_script.get("word_count", 0):
                best_script = normalized
        except Exception as exc:
            logger.warning("Falló generación de guion con %s: %s", model, exc)

    if best_script is not None:
        return best_script

    logger.warning("Todos los modelos Gemini fallaron; usando guion de respaldo.")
    return build_fallback_script(dt_local, weather, dollar, news)
