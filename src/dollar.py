"""Argentine dollar exchange rates fetcher using DolarApi."""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

import requests

from .config import (
    DOLAR_API_URL,
    DOLAR_CASAS,
    HTTP_TIMEOUT_SECONDS,
    HTTP_USER_AGENT,
)

logger = logging.getLogger(__name__)

CASA_DISPLAY_NAMES: Dict[str, str] = {
    "oficial": "Dólar Oficial",
    "blue": "Dólar Blue",
    "bolsa": "Dólar MEP (Bolsa)",
    "contadoconliqui": "Dólar CCL",
}


def format_ars(value: Optional[float]) -> str:
    """Format a peso figure in Argentine notation ($1.234,50 or $1.234)."""
    if value is None:
        return "N/D"
    val = float(value)
    if val.is_integer():
        return "$" + f"{int(val):,}".replace(",", ".")
    formatted = f"{val:,.2f}"
    return "$" + formatted.replace(",", "_").replace(".", ",").replace("_", ".")


def parse_dollar_response(items: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Parse DolarApi list response into selected quotes + spreads."""
    by_casa: Dict[str, Dict[str, Any]] = {}
    for entry in items:
        casa = str(entry.get("casa", "")).lower().strip()
        if casa in DOLAR_CASAS:
            by_casa[casa] = {
                "casa": casa,
                "nombre": CASA_DISPLAY_NAMES.get(casa, entry.get("nombre", casa.title())),
                "compra": entry.get("compra"),
                "venta": entry.get("venta"),
                "compra_fmt": format_ars(entry.get("compra")),
                "venta_fmt": format_ars(entry.get("venta")),
                "fecha_actualizacion": entry.get("fechaActualizacion", ""),
            }

    ordered = [by_casa[c] for c in DOLAR_CASAS if c in by_casa]

    oficial_venta = (by_casa.get("oficial") or {}).get("venta")
    blue_venta = (by_casa.get("blue") or {}).get("venta")
    mep_venta = (by_casa.get("bolsa") or {}).get("venta")

    brecha_blue: Optional[float] = None
    brecha_mep: Optional[float] = None
    if oficial_venta and float(oficial_venta) > 0:
        if blue_venta:
            brecha_blue = round(((float(blue_venta) - float(oficial_venta)) / float(oficial_venta)) * 100, 1)
        if mep_venta:
            brecha_mep = round(((float(mep_venta) - float(oficial_venta)) / float(oficial_venta)) * 100, 1)

    return {
        "available": bool(ordered),
        "quotes": ordered,
        "by_casa": by_casa,
        "brecha_blue_pct": brecha_blue,
        "brecha_mep_pct": brecha_mep,
    }


def fetch_dollar() -> Dict[str, Any]:
    """Fetch Argentine dollar rates (oficial, blue, bolsa/MEP, contadoconliqui)."""
    try:
        resp = requests.get(
            DOLAR_API_URL,
            headers={"User-Agent": HTTP_USER_AGENT},
            timeout=HTTP_TIMEOUT_SECONDS,
        )
        resp.raise_for_status()
        parsed = parse_dollar_response(resp.json())
        logger.info("Cotizaciones dólar obtenidas: %d tipos", len(parsed.get("quotes", [])))
        return parsed
    except Exception as exc:
        logger.warning("No se pudo obtener cotización del dólar desde DolarApi: %s", exc)
        return {
            "available": False,
            "quotes": [],
            "by_casa": {},
            "brecha_blue_pct": None,
            "brecha_mep_pct": None,
        }


def format_dollar_for_prompt(dollar: Dict[str, Any]) -> str:
    """Format dollar quotes concisely for the LLM prompt."""
    if not dollar.get("available"):
        return "Dólar Argentina: cotizaciones temporalmente no disponibles en DolarApi."

    lines = ["Cotizaciones del dólar en Argentina (DolarApi):"]
    for q in dollar["quotes"]:
        lines.append(f"- {q['nombre']}: compra {q['compra_fmt']} / venta {q['venta_fmt']}")
    if dollar.get("brecha_blue_pct") is not None:
        lines.append(f"- Brecha Blue vs Oficial: {dollar['brecha_blue_pct']}%")
    if dollar.get("brecha_mep_pct") is not None:
        lines.append(f"- Brecha MEP vs Oficial: {dollar['brecha_mep_pct']}%")
    return "\n".join(lines)
