"""Daily Rioplatense podcast script generator using Gemini API."""

from __future__ import annotations

import json
import logging
import os
import re
import time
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
    (1, "Apertura, Clima en MDQ (hoy y próximos días) y Dólar", 250),
    (2, "Mar del Plata al día", 260),
    (3, "Panorama Nacional", 260),
    (4, "Panorama Internacional", 240),
    (5, "Economía y Bolsillo", 220),
    (6, "Tech e Inteligencia Artificial", 210),
    (7, "Deportes y Mundo River", 280),
    (8, "Espectáculos, Streaming y Cierre con Cita Célebre", 280),
]

FALLBACK_QUOTES = [
    ("La disciplina tarde o temprano vencerá a la inteligencia.", "Yokoi Kenji"),
    ("No cuentes los días, hacé que los días cuenten.", "Muhammad Ali"),
    ("El secreto para salir adelante es empezar.", "Mark Twain"),
    ("La mejor forma de predecir el futuro es crearlo.", "Peter Drucker"),
    ("Caminante, no hay camino, se hace camino al andar.", "Antonio Machado"),
    ("La suerte es lo que sucede cuando la preparación se encuentra con la oportunidad.", "Séneca"),
    ("Todo parece imposible hasta que se hace.", "Nelson Mandela"),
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

    return f"""Sos el productor y guionista jefe de "Buenos Días Sebastián", un podcast diario personalizado de noticias para escuchar a las 8:00 AM en iPhone y CarPlay en Mar del Plata, Argentina.

Fecha del episodio: {date_label} (edición matutina para salir a las 8:00 AM en Mar del Plata).

DATOS REALES DE HOY (usá EXCLUSIVAMENTE esta información, NO inventes noticias ni números):

--- CLIMA MAR DEL PLATA (HOY Y PRÓXIMOS DÍAS) ---
{weather_txt}

--- DÓLAR ARGENTINA ---
{dollar_txt}

--- NOTICIAS VERIFICADAS (ÚLTIMAS 30 HORAS) ---
{news_txt}

REQUISITOS DEL GUION:
1. Dos conductores con excelente química:
   - "Sofia": conductora cálida, ágil y periodística, marca el ritmo del programa.
   - "Martin": co-conductor relajado, ocurrente y claro, aporta contexto, mirada práctica y humor medido.
   - Saluden con cercanía a Sebastián al arrancar ("¡Buenos días Sebastián!", "¡Arrancamos una nueva edición de Buenos Días Sebastián!") y al despedirse, sin resultar repetitivos en cada bloque.
2. Español rioplatense 100% natural y auténtico (voseo real: vos, tenés, podés, mirá, arrancamos, che, la Feliz, la costa, el café o el mate en el auto), sin caer en exageraciones caricaturescas.
3. Extensión objetivo: ~2000 palabras en total (entre 1800 y 2250 palabras), para lograr 10 a 14 minutos de audio ágil y dinámico.
4. Estructura obligatoria de EXACTAMENTE 8 bloques:
{block_lines}
5. Requisitos especiales por bloque:
   - Bloque 1 (Clima y Dólar): además del clima de hoy en Mar del Plata y el consejo para salir, incluí un pantallazo claro de cómo van a estar los próximos 3 o 4 días en la ciudad (temperaturas, si viene lluvia o mejora), y luego las cotizaciones del dólar.
   - Bloque 4 (Panorama Internacional): resumí las 3 o 4 noticias globales más relevantes del día con contexto claro.
   - Bloque 7 (Deportes y Mundo River): dale un lugar destacado a las novedades de River Plate (Sebastián es hincha de River, así que arranquen o cierren el bloque con el pulso millonario de hoy con buena onda) y luego repasen el resto de lo más importante del deporte.
   - Bloque 8 (Espectáculos y Cierre): combiná novedades de nuevas series, plataformas de streaming y estrenos de películas con algo entretenido de la farándula local argentina. Para cerrar el episodio, terminá SIEMPRE con una frase famosa o cita célebre inspiradora o reflexiva (diciendo claramente quién es el autor o autora) antes del saludo final.
6. Diálogo ágil: turnos naturales de 1 a 4 oraciones; alterná constantemente entre Sofia y Martin con preguntas breves, reacciones reales y transiciones suaves.
7. REGLAS CRÍTICAS PARA SÍNTESIS DE VOZ (TTS):
   - El campo "text" de cada turno se lee LITERALMENTE en voz alta.
   - NUNCA pongas el nombre del hablante dentro de "text" (NO escribas "Sofía:" ni "Martín:").
   - NUNCA pongas acotaciones entre corchetes o paréntesis como [risas], (pausa), [música].
   - NUNCA pongas markdown (sin asteriscos, guiones de lista, hashtags ni URLs).
   - Escribí números, porcentajes y unidades de forma fluida para locución ("veintidós grados" o "22 grados", "por ciento", "kilómetros por hora", "dólar MEP", "dólar CCL").
   - Toda indicación de tono, emoción o ritmo va EXCLUSIVAMENTE en el campo "style" de cada turno (en inglés breve, siempre especificando acento argentino rioplatense, por ejemplo: "Warm, upbeat Argentine Rioplatense accent, smiling morning radio energy").
8. NUNCA digas ni menciones la fuente, el diario, el portal, el medio ni la API al dar las noticias, el clima o el dólar (PROHIBIDO decir "según 0223", "contaba La Capital", "en Infobae", "Clarín", "La Nación", "Qué Digital", "El Marplatense", "Ahora Mar del Plata", "La Página Millonaria", "Teleshow", "según los medios", etc.). Contá las noticias y los datos directamente, con naturalidad.
9. No tomes postura partidaria militante: tono equilibrado, informativo, ameno y útil para arrancar el día manejando.

DEVOLVÉ ÚNICAMENTE UN OBJETO JSON VÁLIDO con esta estructura exacta:
{{
  "episode_title": "Buenos Días Sebastián — <Día y fecha corta>: <gancho breve de 5-9 palabras>",
  "episode_summary": "Resumen atractivo de 2 a 3 oraciones para Apple Podcasts y CarPlay con los temas clave del día.",
  "highlights": [
    {{"category": "Mar del Plata", "headline": "Titular breve", "summary": "Una oración concreta"}},
    {{"category": "Nacionales", "headline": "Titular breve", "summary": "Una oración concreta"}},
    {{"category": "Internacionales", "headline": "Titular breve", "summary": "Una oración concreta"}},
    {{"category": "Economía", "headline": "Titular breve", "summary": "Una oración concreta"}},
    {{"category": "Tech e IA", "headline": "Titular breve", "summary": "Una oración concreta"}},
    {{"category": "River Plate y Deportes", "headline": "Titular breve", "summary": "Una oración concreta"}},
    {{"category": "Espectáculos y Streaming", "headline": "Titular breve", "summary": "Una oración concreta"}}
  ],
  "blocks": [
    {{
      "id": 1,
      "title": "Apertura, Clima en MDQ (hoy y próximos días) y Dólar",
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
        title = f"Buenos Días Sebastián — {date_label.capitalize()}"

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


SCRIPT_RESPONSE_SCHEMA: Dict[str, Any] = {
    "type": "OBJECT",
    "required": ["episode_title", "episode_summary", "highlights", "blocks"],
    "properties": {
        "episode_title": {"type": "STRING"},
        "episode_summary": {"type": "STRING"},
        "highlights": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "required": ["category", "headline", "summary"],
                "properties": {
                    "category": {"type": "STRING"},
                    "headline": {"type": "STRING"},
                    "summary": {"type": "STRING"},
                },
            },
        },
        "blocks": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "required": ["id", "title", "turns"],
                "properties": {
                    "id": {"type": "INTEGER"},
                    "title": {"type": "STRING"},
                    "turns": {
                        "type": "ARRAY",
                        "items": {
                            "type": "OBJECT",
                            "required": ["speaker", "style", "text"],
                            "properties": {
                                "speaker": {"type": "STRING", "enum": ["Sofia", "Martin"]},
                                "style": {"type": "STRING"},
                                "text": {"type": "STRING"},
                            },
                        },
                    },
                },
            },
        },
    },
}


def call_gemini_script(
    model: str,
    prompt: str,
    api_key: str,
    max_retries: int = 2,
) -> Dict[str, Any]:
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
            "maxOutputTokens": 16384,
            "responseMimeType": "application/json",
            "responseSchema": SCRIPT_RESPONSE_SCHEMA,
        },
    }
    headers = {
        "x-goog-api-key": api_key,
        "Content-Type": "application/json",
    }

    body: Optional[Dict[str, Any]] = None
    last_err: Optional[Exception] = None
    for attempt in range(max_retries + 1):
        try:
            resp = requests.post(url, headers=headers, json=payload, timeout=120)
            if resp.status_code in (429, 500, 502, 503, 504):
                last_err = RuntimeError(f"HTTP {resp.status_code} en {model}: {resp.text[:200]}")
                if attempt < max_retries:
                    wait_sec = 5 * (attempt + 1)
                    logger.warning(
                        "%s devolvió HTTP %d; reintentando en %ds (%d/%d)...",
                        model,
                        resp.status_code,
                        wait_sec,
                        attempt + 1,
                        max_retries,
                    )
                    time.sleep(wait_sec)
                    continue
                raise last_err
            resp.raise_for_status()
            body = resp.json()
            break
        except Exception as exc:
            last_err = exc
            err_s = str(exc)
            if attempt < max_retries and not any(code in err_s for code in ("400", "401", "403")):
                wait_sec = 5 * (attempt + 1)
                logger.warning("Error temporal en %s (%s); reintentando en %ds...", model, exc, wait_sec)
                time.sleep(wait_sec)
                continue
            raise

    if body is None:
        raise RuntimeError(f"Sin respuesta de {model}: {last_err}")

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

    # Block 1: Weather (today + upcoming days) & Dollar
    if weather.get("available"):
        clima_line = (
            f"En Mar del Plata arrancamos con {weather.get('current_temp')} grados y "
            f"{str(weather.get('current_condition', '')).lower()}. "
            f"Para hoy se espera una mínima de {weather.get('temp_min')} grados, "
            f"una máxima de {weather.get('temp_max')} grados y {weather.get('rain_prob_max')} por ciento "
            f"de probabilidad de lluvia. Consejo para salir a las ocho: {weather.get('commute_tip')}."
        )
        upcoming = weather.get("upcoming_days") or []
        if upcoming:
            up_str = ", ".join(
                f"el {d['day_name'].lower()} con {d['condition'].lower()}, mínima de {d['temp_min']} y máxima de {d['temp_max']} grados"
                for d in upcoming[:3]
            )
            clima_line += f" Y mirando los próximos días: {up_str}."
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
            "title": "Apertura, Clima en MDQ (hoy y próximos días) y Dólar",
            "turns": [
                {
                    "speaker": "Sofia",
                    "style": DEFAULT_STYLES["Sofia"],
                    "text": (
                        f"¡Buenos días Sebastián! Arrancamos una nueva edición de Buenos Días Sebastián "
                        f"este {date_label} desde Mar del Plata. Ya sea con el mate o saliendo en el auto a las ocho, "
                        "te acompañamos con todo lo que necesitás saber hoy."
                    ),
                },
                {
                    "speaker": "Martin",
                    "style": DEFAULT_STYLES["Martin"],
                    "text": f"¡Buenos días Sofi y buen día Sebastián! Vamos directo al clima en La Feliz: {clima_line}",
                },
                {
                    "speaker": "Sofia",
                    "style": DEFAULT_STYLES["Sofia"],
                    "text": f"Perfecto para planificar la semana. ¿Y cómo arrancan los dólares hoy, Martín? {dolar_line}",
                },
            ],
        }
    ]

    cat_order = [
        (2, ["locales_mdp"], "Mar del Plata al día"),
        (3, ["nacionales"], "Panorama Nacional"),
        (4, ["internacionales"], "Panorama Internacional"),
        (5, ["economia"], "Economía y Bolsillo"),
        (6, ["tech_ia"], "Tech e Inteligencia Artificial"),
        (7, ["deportes_river", "deportes"], "Deportes y Mundo River"),
        (8, ["espectaculos"], "Espectáculos, Streaming y Cierre con Cita Célebre"),
    ]

    highlights: List[Dict[str, str]] = []
    for bid, cat_keys, block_title in cat_order:
        items: List[Dict[str, Any]] = []
        for ck in cat_keys:
            take = 2 if len(cat_keys) > 1 else 3
            items.extend(news.get(ck, [])[:take])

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
                        "text": sanitize_spoken_text(f"{item['title']}.{summary_text}"),
                    }
                )
            highlights.append(
                {
                    "category": CATEGORY_LABELS.get(cat_keys[0], block_title),
                    "headline": items[0]["title"],
                    "summary": items[0].get("summary") or items[0]["title"],
                }
            )

        if bid == 8:
            quote_text, quote_author = FALLBACK_QUOTES[dt_local.timetuple().tm_yday % len(FALLBACK_QUOTES)]
            turns.append(
                {
                    "speaker": "Sofia",
                    "style": DEFAULT_STYLES["Sofia"],
                    "text": (
                        f"Antes de despedirnos, te dejamos la frase del día de {quote_author}: "
                        f"{quote_text}"
                    ),
                }
            )
            turns.append(
                {
                    "speaker": "Martin",
                    "style": DEFAULT_STYLES["Martin"],
                    "text": "¡Que tengas una gran jornada, Sebastián! Manejá tranquilo por Mar del Plata y nos encontramos mañana.",
                }
            )

        blocks.append({"id": bid, "title": block_title, "turns": turns})

    script = {
        "episode_title": f"Buenos Días Sebastián — {date_label.capitalize()}",
        "episode_summary": (
            f"Resumen informativo de Mar del Plata del {date_label}: clima extendido, dólar, "
            "noticias locales, nacionales, internacionales, economía, tecnología, River Plate y espectáculos."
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
    """Generate the 8-block Rioplatense script trying gemini-3.5-flash-lite then gemini-3.8-flash."""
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
            if wc >= 1200 and len(normalized["blocks"]) >= 8:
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
