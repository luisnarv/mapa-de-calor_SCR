"""Consulta de la matriz de recomendación de alcance por NIC, proyecto y actividad.

Solo lee `dbanalitica.matriz_alcance`, que llena cada madrugada el `correr_matriz.py` de cada
proyecto (`Modelos/Recomendacion Alcance`, `Modelos/Recomendacion Alcance ELECTROHUILA` y
`Modelos/Recomendacion Cobro`). Aquí no se calcula nada: el modelo tarda minutos para todos los NICs
y no cabe en una petición. El % es el de la última corrida que terminó: si una falla, se sigue
sirviendo el del día anterior.

El % no significa lo mismo en cada actividad: en SCR es que la orden salga efectiva con el alcance
recomendado; en cobros, que la cuenta pague si se la visita el día del cálculo.
"""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.schemas.matriz_alcance import ConsultaMatrizResponse, RecomendacionNic

# Una combinación entra aquí cuando su corrida diaria ya llena la tabla. Antes de eso respondería
# que ningún NIC existe, que es falso: mejor decir que la matriz todavía no está.
MATRICES_DISPONIBLES: frozenset[tuple[str, str]] = frozenset(
    {("aire", "scr"), ("electrohuila", "scr"), ("aire", "cobros")}
)

# Aire SCR se lee de la vista para que «no encontrado» siga significando «fuera del universo de
# recomendacion_aire_scr». Los demás no tienen vista base: su universo es lo que dejó la corrida.
_CONSULTA_AIRE_SCR = text(
    "SELECT nic, pct_recomendado "
    "FROM dbanalitica.matriz_alcance_completa WHERE nic = ANY(:nics)"
)
_CONSULTA_TABLA = text(
    "SELECT nic, pct_recomendado FROM dbanalitica.matriz_alcance "
    "WHERE proyecto = :proyecto AND actividad = :actividad AND nic = ANY(:nics)"
)


class MatrizNoDisponible(Exception):
    """Todavía no hay matriz para ese proyecto y actividad."""

    def __init__(self, proyecto: str, actividad: str) -> None:
        disponibles = ", ".join(f"{p}/{a}" for p, a in sorted(MATRICES_DISPONIBLES))
        super().__init__(
            f"Todavía no hay matriz de alcance para {proyecto}/{actividad}. "
            f"Disponibles: {disponibles}."
        )


class MatrizAlcanceService:
    async def consultar(
        self, sesion: AsyncSession, nics: list[str], proyecto: str, actividad: str
    ) -> ConsultaMatrizResponse:
        if (proyecto, actividad) not in MATRICES_DISPONIBLES:
            raise MatrizNoDisponible(proyecto, actividad)
        if (proyecto, actividad) == ("aire", "scr"):
            consulta, parametros = _CONSULTA_AIRE_SCR, {"nics": nics}
        else:
            consulta = _CONSULTA_TABLA
            parametros = {"nics": nics, "proyecto": proyecto, "actividad": actividad}
        filas = (await sesion.execute(consulta, parametros)).mappings().all()
        por_nic = {str(f["nic"]): f for f in filas}
        encontrados = [por_nic[n] for n in nics if n in por_nic]
        # El campo float convierte el Decimal de Postgres: sin él saldría como texto ("98.5").
        resultados = [
            RecomendacionNic(nic=str(f["nic"]), pct_recomendado=f["pct_recomendado"])
            for f in encontrados
        ]
        return ConsultaMatrizResponse(
            solicitados=len(nics),
            encontrados=len(resultados),
            no_encontrados=[n for n in nics if n not in por_nic],
            resultados=resultados,
        )
