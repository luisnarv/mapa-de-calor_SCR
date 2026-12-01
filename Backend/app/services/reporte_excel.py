"""Genera los reportes en Excel (operativo y de reacción de pago) en segundo plano.

Cobros tarda más de tres minutos: una petición abierta todo ese tiempo la cortaría
cualquier proxy. Por eso se lanza una vez y el cliente pregunta hasta que esté.
El nombre del archivo lleva la fecha de `data.json`, así el mismo reporte se
reutiliza hasta que el ETL publique cifras nuevas.
"""

from __future__ import annotations

import logging
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from threading import Lock, Thread

from app.core.config import BACKEND_ROOT, settings

logger = logging.getLogger(__name__)

# Dentro de Backend/ y no en la raíz del repo: en el servidor solo se despliega Backend/.
SCRIPTS = {
    "operativo": BACKEND_ROOT / "scripts" / "export_excel.py",
    "reaccion": BACKEND_ROOT / "scripts" / "reporte_reaccion.py",
}
CARPETA = Path(tempfile.gettempdir()) / "reportes_mapa"
TIMEOUT_SEGUNDOS = 900

_candado = Lock()
_en_curso: set[tuple[str, str]] = set()
_errores: dict[tuple[str, str], str] = {}


class ReporteFallido(Exception):
    """El mensaje se le muestra al usuario."""


def _ruta_destino(proceso: str, tipo: str) -> Path:
    datos = settings.DATA_DIR / proceso / "data.json"
    if not datos.is_file():
        raise ReporteFallido(f"No hay datos de {proceso}: falta {datos}. Corre el ETL.")
    return CARPETA / f"{tipo}_{proceso}_{datos.stat().st_mtime_ns}.xlsx"


def _generar(proceso: str, tipo: str, destino: Path) -> None:
    script = SCRIPTS[tipo]
    clave = (proceso, tipo)
    # Se escribe aparte y se renombra al final: `is_file` no puede ver un libro a medias.
    parcial = destino.with_suffix(f".{os.getpid()}.parcial.xlsx")
    try:
        if not script.is_file():
            raise ReporteFallido(f"El servidor no tiene Backend/scripts/{script.name}. Despliégalo.")
        CARPETA.mkdir(exist_ok=True)
        subprocess.run(
            [sys.executable, "-X", "utf8", str(script), proceso,
             "--datos", str(settings.DATA_DIR / proceso), "--salida", str(parcial)],
            check=True, capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=TIMEOUT_SEGUNDOS,
        )
        os.replace(parcial, destino)
        for viejo in CARPETA.glob(f"{tipo}_{proceso}_*.xlsx"):
            if viejo != destino and ".parcial." not in viejo.name:
                viejo.unlink(missing_ok=True)
    except ReporteFallido as exc:
        _errores[clave] = str(exc)
    except subprocess.CalledProcessError as exc:
        logger.error("%s falló para %s: %s", script.name, proceso, exc.stderr[-2000:])
        _errores[clave] = "No se pudo generar el reporte. Revisa el log del backend y reintenta."
    except Exception:
        logger.exception("No se pudo generar el reporte %s de %s.", tipo, proceso)
        _errores[clave] = "No se pudo generar el reporte. Revisa el log del backend y reintenta."
    finally:
        parcial.unlink(missing_ok=True)
        with _candado:
            _en_curso.discard(clave)


def solicitar(proceso: str, tipo: str = "operativo") -> Path | None:
    """Devuelve el libro si ya está; si no, lo pone a generar y devuelve None."""
    destino = _ruta_destino(proceso, tipo)
    clave = (proceso, tipo)
    with _candado:
        if destino.is_file():
            return destino
        error = _errores.pop(clave, None)
        if error:
            raise ReporteFallido(error)
        if clave not in _en_curso:
            _en_curso.add(clave)
            Thread(target=_generar, args=(proceso, tipo, destino), daemon=True).start()
    return None
