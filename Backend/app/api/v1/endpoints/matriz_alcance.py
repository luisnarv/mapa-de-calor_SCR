"""Consulta de la matriz de recomendación de alcance. Solo traduce HTTP.

Sin autenticación por decisión explícita (2026-11-13). Solo devuelve el % del alcance recomendado,
pero igual dice qué NICs tienen gestiones: antes de publicarlo fuera de la red interna hay que
ponerle al menos una clave.
"""

from fastapi import APIRouter, HTTPException, Path
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DbSession, MatrizAlcanceDep, MatrizDestinoDep
from app.schemas.matriz_alcance import (
    ConsultaMatrizRequest,
    ConsultaMatrizResponse,
    RecomendacionNic,
)
from app.services.matriz_alcance_service import MatrizAlcanceService, MatrizNoDisponible

router = APIRouter()


async def _consultar(
    matriz: MatrizAlcanceService, sesion: AsyncSession, nics: list[str], destino: tuple[str, str]
) -> ConsultaMatrizResponse:
    try:
        return await matriz.consultar(sesion, nics, *destino)
    except MatrizNoDisponible as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.post("", response_model=ConsultaMatrizResponse)
async def consultar(
    peticion: ConsultaMatrizRequest, sesion: DbSession, matriz: MatrizAlcanceDep,
    destino: MatrizDestinoDep,
) -> ConsultaMatrizResponse:
    """El % del alcance recomendado para hasta 5.000 NICs a la vez, en el orden pedido."""
    return await _consultar(matriz, sesion, peticion.nics, destino)


@router.get("/{nic}", response_model=RecomendacionNic)
async def consultar_uno(
    sesion: DbSession, matriz: MatrizAlcanceDep, destino: MatrizDestinoDep,
    nic: str = Path(pattern=r"^\d+$"),
) -> RecomendacionNic:
    r = await _consultar(matriz, sesion, [nic], destino)
    if not r.resultados:
        proyecto, actividad = destino
        raise HTTPException(
            status_code=404,
            detail=f"El NIC {nic} no tiene gestiones de {actividad.upper()} en {proyecto}: "
                   "no hay nada que recomendarle.",
        )
    return r.resultados[0]
