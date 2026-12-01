"""Descarga de los reportes en Excel (operativo y reacción de pago). Solo traduce HTTP."""

from typing import Literal

from fastapi import APIRouter, HTTPException, Response
from fastapi.responses import FileResponse

from app.services import reporte_excel

router = APIRouter()
NOMBRES = {"operativo": "Reporte_Operativo", "reaccion": "Reaccion_Pago"}


@router.get("/{proceso}")
def descargar(
    proceso: Literal["scr", "cobros"], tipo: Literal["operativo", "reaccion"] = "operativo"
) -> Response:
    """Responde 202 mientras se genera y 200 con el libro cuando está listo."""
    try:
        archivo = reporte_excel.solicitar(proceso, tipo)
    except reporte_excel.ReporteFallido as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    if archivo is None:
        return Response(status_code=202)
    return FileResponse(
        archivo,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        filename=f"{NOMBRES[tipo]}_{proceso.upper()}.xlsx",
    )
