"""Recordatorio automático: el `overrides` temporal de zustand en `frontend/package.json`."""

import datetime
import json
from collections.abc import Mapping
from pathlib import Path

from app.config import RAIZ_REPO

# La 5.1.1 de zustand se publicó el 2026-12-22 y cumple 7 días el 2026-12-29: desde el día
# siguiente el `overrides` debe quitarse (ADR 0005, Consecuencias). Dependabot no actualiza los
# `overrides`, así que esta prueba reemplaza a la memoria.
FECHA_LIMITE_OVERRIDE_ZUSTAND = datetime.date(2026, 12, 30)


def _override_vencido(paquete: Mapping[str, object], hoy: datetime.date) -> bool:
    overrides = paquete.get("overrides")
    tiene = isinstance(overrides, dict) and "zustand" in overrides
    return tiene and hoy >= FECHA_LIMITE_OVERRIDE_ZUSTAND


def test_el_override_de_zustand_se_considera_vencido_desde_la_fecha_limite() -> None:
    con = {"overrides": {"zustand": "5.1.0"}}
    assert not _override_vencido(con, datetime.date(2026, 12, 29))
    assert _override_vencido(con, datetime.date(2026, 12, 30))
    assert _override_vencido(con, datetime.date(2027, 3, 1))
    assert not _override_vencido({}, datetime.date(2027, 3, 1))
    assert not _override_vencido({"overrides": {"otro": "1.0.0"}}, datetime.date(2027, 3, 1))
    assert not _override_vencido({"overrides": None}, datetime.date(2027, 3, 1))


def test_el_override_temporal_de_zustand_no_sigue_despues_de_la_fecha_limite() -> None:
    ruta = Path(RAIZ_REPO) / "frontend" / "package.json"
    paquete = json.loads(ruta.read_text(encoding="utf-8"))
    assert not _override_vencido(paquete, datetime.date.today()), (
        "Quite `overrides.zustand` de frontend/package.json (y regenere package-lock.json): "
        "la versión 5.1.1 ya tiene más de 7 días de publicada (ver ADR 0005, Consecuencias)."
    )
