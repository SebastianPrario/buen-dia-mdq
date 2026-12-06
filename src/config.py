"""Central configuration for Buen Día MDQ."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

# Paths
REPO_ROOT = Path(__file__).resolve().parent.parent
DOCS_DIR = REPO_ROOT / "docs"
EPISODES_DIR = DOCS_DIR / "episodes"
EPISODES_JSON = EPISODES_DIR / "episodes.json"
COVER_PATH = DOCS_DIR / "cover.jpg"
FEED_PATH = DOCS_DIR / "feed.xml"
INDEX_HTML_PATH = DOCS_DIR / "index.html"
SUMMARY_HTML_PATH = DOCS_DIR / "resumen-hoy.html"

# Public Site & Podcast Metadata
SITE_BASE_URL = "https://SebastianPrario.github.io/buen-dia-mdq"
PODCAST_TITLE = "Buenos Días Sebastián"
PODCAST_SUBTITLE = (
    "Tu resumen diario de Mar del Plata, clima extendido, dólar, noticias, "
    "mundo, River Plate y espectáculos para arrancar la mañana."
)
PODCAST_DESCRIPTION = (
    "Buenos Días Sebastián es un podcast diario automático en español rioplatense hecho para "
    "salir a las 8:00 AM en Mar del Plata. Cada mañana Sofía y Martín repasan el clima en La Feliz "
    "y los próximos días, el dólar en Argentina y las noticias de Mar del Plata, el país, el mundo, "
    "economía, tecnología e IA, deportes con foco en River Plate, espectáculos (series, streaming, "
    "cine y farándula local) y un cierre con una cita célebre."
)
PODCAST_AUTHOR = "Buenos Días Sebastián · Sofía y Martín"
PODCAST_OWNER_NAME = "Buenos Días Sebastián"
PODCAST_OWNER_EMAIL = "buendiamdq@users.noreply.github.com"
PODCAST_LANGUAGE = "es-ar"
PODCAST_CATEGORY = "News"
PODCAST_SUBCATEGORY = "Daily News"
MAX_EPISODES = 10

# Location & Timezone (Mar del Plata, Argentina)
TIMEZONE_NAME = "America/Argentina/Buenos_Aires"
MDP_LAT = -38.0055
MDP_LON = -57.5426

# External Data APIs
OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
DOLAR_API_URL = "https://dolarapi.com/v1/dolares"
DOLAR_CASAS = ("oficial", "blue", "bolsa", "contadoconliqui")

# News Filtering & Deduplication
NEWS_MAX_AGE_HOURS = 30
HTTP_TIMEOUT_SECONDS = 20
HTTP_USER_AGENT = (
    "Mozilla/5.0 (compatible; BuenosDiasSebastian/1.0; +https://SebastianPrario.github.io/buen-dia-mdq)"
)

# Gemini Script Generation Models (primary -> fallback)
GEMINI_GENERATE_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
GEMINI_SCRIPT_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-3.8-flash",
]

# Gemini 3.8 Flash TTS Multi-Speaker via Interactions API
GEMINI_INTERACTIONS_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/interactions"
GEMINI_TTS_MODEL = "gemini-3.8-flash-tts"
GEMINI_SPEAKER_VOICES = {
    "Sofia": "Kore",
    "Martin": "Charon",
}

# Edge TTS Fallback Voices (Argentine Spanish)
EDGE_TTS_VOICES = {
    "Sofia": "es-AR-ElenaNeural",
    "Martin": "es-AR-TomasNeural",
}
EDGE_TTS_RATE = "+25%"

# Voice Speed & Audio Mastering Settings
SPEECH_SPEED_FACTOR = 1.20
TARGET_LUFS = -16.0
TARGET_TP = -1.5
TARGET_LRA = 11.0
MP3_BITRATE = "128k"
AUDIO_SAMPLE_RATE = 44100


@dataclass(frozen=True)
class FeedSource:
    name: str
    url: str
    fallback_url: Optional[str] = None
    is_google_news: bool = False


CATEGORY_LABELS: Dict[str, str] = {
    "locales_mdp": "Mar del Plata",
    "nacionales": "Nacionales",
    "internacionales": "Internacionales",
    "economia": "Economía",
    "tech_ia": "Tech e IA",
    "deportes_river": "River Plate",
    "deportes": "Deportes",
    "espectaculos": "Espectáculos, Streaming y Cine",
}

CATEGORY_LIMITS: Dict[str, int] = {
    "locales_mdp": 10,
    "nacionales": 8,
    "internacionales": 8,
    "economia": 7,
    "tech_ia": 6,
    "deportes_river": 5,
    "deportes": 7,
    "espectaculos": 9,
}

RSS_FEEDS: Dict[str, List[FeedSource]] = {
    "locales_mdp": [
        FeedSource(
            name="0223",
            url="https://news.google.com/rss/search?q=site:0223.com.ar/nota+when:1d&hl=es-419&gl=AR&ceid=AR:es-419",
            is_google_news=True,
        ),
        FeedSource(
            name="Ahora Mar del Plata",
            url="https://news.google.com/rss/search?q=site:ahoramardelplata.com.ar+when:1d&hl=es-419&gl=AR&ceid=AR:es-419",
            is_google_news=True,
        ),
        FeedSource(
            name="Qué Digital",
            url="https://quedigital.com.ar/feed/",
            fallback_url="https://news.google.com/rss/search?q=site:quedigital.com.ar+when:1d&hl=es-419&gl=AR&ceid=AR:es-419",
        ),
        FeedSource(
            name="La Capital MdP",
            url="https://news.google.com/rss/search?q=site:lacapitalmdp.com+when:1d&hl=es-419&gl=AR&ceid=AR:es-419",
            is_google_news=True,
        ),
        FeedSource(
            name="El Marplatense",
            url="https://news.google.com/rss/search?q=site:elmarplatense.com+when:1d&hl=es-419&gl=AR&ceid=AR:es-419",
            is_google_news=True,
        ),
    ],
    "nacionales": [
        FeedSource(
            name="Infobae Política",
            url="https://www.infobae.com/arc/outboundfeeds/rss/category/politica/",
        ),
        FeedSource(
            name="Infobae Sociedad",
            url="https://www.infobae.com/arc/outboundfeeds/rss/category/sociedad/",
        ),
        FeedSource(
            name="Clarín",
            url="https://www.clarin.com/rss/lo-ultimo/",
        ),
        FeedSource(
            name="La Nación",
            url="https://www.lanacion.com.ar/arc/outboundfeeds/rss/",
        ),
    ],
    "internacionales": [
        FeedSource(
            name="Clarín Mundo",
            url="https://www.clarin.com/rss/mundo/",
        ),
        FeedSource(
            name="Infobae Mundo",
            url="https://www.infobae.com/arc/outboundfeeds/rss/category/america/mundo/",
        ),
        FeedSource(
            name="La Nación El Mundo",
            url="https://www.lanacion.com.ar/arc/outboundfeeds/rss/category/el-mundo/",
            fallback_url="https://news.google.com/rss/search?q=site:lanacion.com.ar/el-mundo+when:1d&hl=es-419&gl=AR&ceid=AR:es-419",
        ),
    ],
    "economia": [
        FeedSource(
            name="Infobae Economía",
            url="https://www.infobae.com/arc/outboundfeeds/rss/category/economia/",
            fallback_url="https://news.google.com/rss/search?q=site:infobae.com/economia+when:1d&hl=es-419&gl=AR&ceid=AR:es-419",
        ),
        FeedSource(
            name="Clarín Economía",
            url="https://www.clarin.com/rss/economia/",
        ),
        FeedSource(
            name="La Nación Economía",
            url="https://www.lanacion.com.ar/arc/outboundfeeds/rss/category/economia/",
            fallback_url="https://news.google.com/rss/search?q=site:lanacion.com.ar/economia+when:1d&hl=es-419&gl=AR&ceid=AR:es-419",
        ),
    ],
    "tech_ia": [
        FeedSource(
            name="Infobae Tecno",
            url="https://www.infobae.com/arc/outboundfeeds/rss/category/tecno/",
            fallback_url="https://news.google.com/rss/search?q=site:infobae.com/tecno+when:1d&hl=es-419&gl=AR&ceid=AR:es-419",
        ),
        FeedSource(
            name="Clarín Tecnología",
            url="https://www.clarin.com/rss/tecnologia/",
        ),
        FeedSource(
            name="La Nación Tecnología",
            url="https://www.lanacion.com.ar/arc/outboundfeeds/rss/category/tecnologia/",
            fallback_url="https://news.google.com/rss/search?q=site:lanacion.com.ar/tecnologia+when:1d&hl=es-419&gl=AR&ceid=AR:es-419",
        ),
    ],
    "deportes_river": [
        FeedSource(
            name="River Plate Noticias",
            url="https://news.google.com/rss/search?q=%22River+Plate%22+when:2d&hl=es-419&gl=AR&ceid=AR:es-419",
            is_google_news=True,
        ),
        FeedSource(
            name="La Página Millonaria",
            url="https://news.google.com/rss/search?q=site:lapaginamillonaria.com+when:2d&hl=es-419&gl=AR&ceid=AR:es-419",
            is_google_news=True,
        ),
    ],
    "deportes": [
        FeedSource(
            name="Infobae Deportes",
            url="https://www.infobae.com/arc/outboundfeeds/rss/category/deportes/",
            fallback_url="https://news.google.com/rss/search?q=site:infobae.com/deportes+when:1d&hl=es-419&gl=AR&ceid=AR:es-419",
        ),
        FeedSource(
            name="Clarín Deportes",
            url="https://www.clarin.com/rss/deportes/",
        ),
        FeedSource(
            name="La Nación Deportes",
            url="https://www.lanacion.com.ar/arc/outboundfeeds/rss/category/deportes/",
            fallback_url="https://news.google.com/rss/search?q=site:lanacion.com.ar/deportes+when:1d&hl=es-419&gl=AR&ceid=AR:es-419",
        ),
    ],
    "espectaculos": [
        FeedSource(
            name="Clarín Cine",
            url="https://www.clarin.com/rss/espectaculos/cine/",
        ),
        FeedSource(
            name="Clarín TV",
            url="https://www.clarin.com/rss/espectaculos/tv/",
        ),
        FeedSource(
            name="Streaming y Series",
            url="https://news.google.com/rss/search?q=(Netflix+OR+Max+OR+Disney+OR+Prime+Video+OR+estrenos+cine+OR+series)+when:2d&hl=es-419&gl=AR&ceid=AR:es-419",
            is_google_news=True,
        ),
        FeedSource(
            name="Infobae Teleshow",
            url="https://www.infobae.com/arc/outboundfeeds/rss/category/teleshow/",
        ),
        FeedSource(
            name="Clarín Espectáculos",
            url="https://www.clarin.com/rss/espectaculos/",
        ),
    ],
}

SPANISH_DAYS = [
    "lunes",
    "martes",
    "miércoles",
    "jueves",
    "viernes",
    "sábado",
    "domingo",
]

SPANISH_MONTHS = [
    "",
    "enero",
    "febrero",
    "marzo",
    "abril",
    "mayo",
    "junio",
    "julio",
    "agosto",
    "septiembre",
    "octubre",
    "noviembre",
    "diciembre",
]
