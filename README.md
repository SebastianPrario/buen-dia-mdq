# 🎙️ Buen Día MDQ

Podcast diario **100% gratuito y automático** pensado para escuchar en **iPhone, Apple Podcasts y CarPlay** saliendo a las **8:00 AM** en **Mar del Plata, Argentina**.

Cada mañana a las **06:45 AM hora Argentina** (`09:45 UTC`), GitHub Actions recopila el clima de La Feliz, las cotizaciones del dólar y las noticias verificadas de las últimas 30 horas, genera una charla amena en español rioplatense entre **Sofía y Martín** (10–14 min, 6 bloques), produce el audio masterizado a **-16 LUFS** y publica automáticamente el feed RSS y el resumen escrito en GitHub Pages.

- **Sitio web:** https://SebastianPrario.github.io/buen-dia-mdq/
- **Feed Apple Podcasts (RSS):** https://SebastianPrario.github.io/buen-dia-mdq/feed.xml
- **Resumen escrito de hoy:** https://SebastianPrario.github.io/buen-dia-mdq/resumen-hoy.html

---

## ⚙️ Cómo funciona

1. **Clima Mar del Plata** ([`src/weather.py`](src/weather.py)): Open-Meteo (`lat -38.0055, lon -57.5426`, zona horaria `America/Argentina/Buenos_Aires`), con evolución horaria (8:00, 13:00, 18:00, 21:00), viento, ráfagas y recomendación práctica para salir.
2. **Dólar Argentina** ([`src/dollar.py`](src/dollar.py)): [DolarApi](https://dolarapi.com/v1/dolares) (`oficial`, `blue`, `bolsa`/MEP y `contadoconliqui`/CCL) con cálculo de brecha.
3. **Noticias RSS verificadas** ([`src/news.py`](src/news.py)): filtrado estricto de últimas **30 horas**, balanceo entre fuentes y deduplicación por similitud:
   - **Locales MdP:** 0223, Ahora Mar del Plata, Qué Digital, La Capital MdP, El Marplatense.
   - **Nacionales:** Infobae (Política y Sociedad), Clarín, La Nación.
   - **Economía:** Infobae Economía, Clarín Economía, La Nación Economía.
   - **Tech / IA:** Infobae Tecno, Clarín Tecnología, La Nación Tecnología.
   - **Deportes y Espectáculos:** Infobae Deportes, Clarín Deportes, La Nación Deportes, Clarín Espectáculos.
4. **Guion conversacional** ([`src/script_generator.py`](src/script_generator.py)): Gemini API (`gemini-3.5-flash-lite` primero, fallback automático a `gemini-3.8-flash`), ~1.900 palabras en 6 bloques con español rioplatense natural entre Sofía y Martín.
5. **Síntesis de voz y masterización** ([`src/audio_engine.py`](src/audio_engine.py)):
   - **Motor principal:** `gemini-3.8-flash-tts` Multi-Speaker vía `POST https://generativelanguage.googleapis.com/v1beta/interactions` (voces `Kore` y `Charon`, sin campo `mode` en `speech_config`, con `annotations: [{"type": "speech_metadata", "speaker": ..., "style": ...}]`).
   - **Respaldo automático:** `edge-tts` (`es-AR-ElenaNeural` y `es-AR-TomasNeural`).
   - **Cortinas musicales sintetizadas** (apertura, separadores de bloque y cierre) + masterización `ffmpeg loudnorm` en dos pasadas a **-16 LUFS** en **MP3 128 kbps** con portada `docs/cover.jpg` embebida.
6. **Publicación y retención** ([`src/publisher.py`](src/publisher.py)): actualiza `docs/feed.xml` (Apple Podcasts RSS 2.0 + iTunes), `docs/index.html` y `docs/resumen-hoy.html`, manteniendo los últimos **10 episodios** y eliminando automáticamente los anteriores.

---

## 🚀 Puesta en marcha (3 pasos)

### 1. Cargar `GEMINI_API_KEY` en GitHub Secrets
1. Generá tu clave gratuita en [Google AI Studio](https://aistudio.google.com/apikey).
2. En este repositorio abrí **Settings → Secrets and variables → Actions → New repository secret**.
3. Creá el secreto:
   - **Name:** `GEMINI_API_KEY`
   - **Secret:** tu clave de Gemini API.

### 2. Activar GitHub Pages desde `/docs`
1. Abrí **Settings → Pages**.
2. En **Build and deployment → Source**, elegí **Deploy from a branch**.
3. En **Branch**, seleccioná **`main`** y carpeta **`/docs`**, y tocá **Save**.
4. Para generar el primer episodio ahora mismo sin esperar a mañana: andá a **Actions → Daily Podcast — Buen Día MDQ → Run workflow**.

### 3. Suscribirte en iPhone / Apple Podcasts / CarPlay
1. Abrí la app **Podcasts** en tu iPhone.
2. Tocá **Biblioteca** → ícono **⋯** (arriba a la derecha) → **Seguir programa mediante URL**.
3. Pegá exactamente:
   ```text
   https://SebastianPrario.github.io/buen-dia-mdq/feed.xml
   ```
4. Tocá **Seguir** y activá las descargas automáticas en los ajustes del programa para tener cada mañana el episodio descargado antes de subirte al auto con **CarPlay**.

---

## 🧪 Desarrollo local

```bash
pip install -r requirements.txt
# Ejecutar tests unitarios (sin necesidad de internet)
python -m unittest discover -s tests -v

# Generar un episodio local (requiere ffmpeg instalado)
export GEMINI_API_KEY="tu_api_key"
python -m src.main
```
