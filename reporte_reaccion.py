"""Reporte de reacción de pago en Excel, a partir de los mismos JSON del mapa.

Reacción = el cliente pagó en el mismo mes de la orden (en o después de la visita) o en
el mes siguiente; lo calcula el ETL (`pagos.py`) y llega en `pts.pg` / `pts.pm`. Aquí
solo se agrupa: recalcularlo desde la base haría que el reporte y el mapa discreparan.
Las órdenes «Sin Clasificar» de SCR no están en esos JSON (el mapa no las muestra), y
cada proceso tiene su carpeta, así que el libro de SCR solo trae SCR.

Va en Python puro (json + openpyxl en modo escritura) y no con pandas como
`export_excel.py`: el detalle por orden pasa de 800 mil filas en cobros y así cabe en
memoria y tarda menos.
"""
from __future__ import annotations

import argparse
import datetime as dt
import glob
import json
import os
from collections import Counter, defaultdict
from typing import Any, Iterator

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Alignment, Font, PatternFill

MESES = ["Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio", "Julio", "Agosto",
         "Septiembre", "Octubre", "Noviembre", "Diciembre"]
# Mismos textos que `payload.texto_pago` del ETL (los trae así `sin_gps.json`).
MISMO, SIGUIENTE, NO = "Sí, mismo mes", "Sí, mes siguiente", "No"
CAB = ["Órdenes", "Reacción mismo mes", "Reacción mes siguiente", "Total reacción",
       "Sin reacción", "% reacción"]


def texto_pago(pg: int, pm: int) -> str:
    return NO if not pg else (SIGUIENTE if pm else MISMO)


def _ordenes(proceso: str, carpeta: str) -> Iterator[dict[str, Any]]:
    """Una fila por orden: las del mapa (data*.json) y las que no tienen GPS."""
    with open(os.path.join(carpeta, "data.json"), encoding="utf-8") as fh:
        principal = json.load(fh)
    dim = principal["dim"]
    inicio = dt.datetime.strptime(principal["meta"]["fecha_min"], "%Y-%m-%d")
    resultados = dim.get("resultados")
    # Brigada homologada: en SCR es la actividad (brigada_homologada); en cobros la
    # actividad es la línea de acción, y la brigada es el tipo de brigada (el plan).
    brigadas, campo_brigada = (dim["acts"], "a") if proceso == "scr" else (dim["brigs"], "g")
    cierres = dim.get("cierres")

    def de_pts(pts: dict[str, list]) -> Iterator[dict[str, Any]]:
        if "pg" not in pts:
            raise SystemExit("Los JSON no traen la reacción de pago (pts.pg). Corre el ETL.")
        pm = pts.get("pm") or [0] * len(pts["pg"])
        for i in range(len(pts["n"])):
            b = pts["b"][i]
            fecha = inicio + dt.timedelta(minutes=pts["m"][i])
            pagado = pts["pg"][i] == 1
            mes_pago = (fecha.replace(day=1) + dt.timedelta(days=32)) if pm[i] else fecha
            yield {
                "NIC": str(pts["nic"][i]),
                "Orden": pts["n"][i],
                "Fecha": fecha.strftime("%Y-%m-%d"),
                "Municipio": dim["munis"][dim["b_muni"][b]],
                "Barrio": dim["barrios"][b].split(" | ", 1)[-1],
                "Brigada": brigadas[pts[campo_brigada][i]],
                # JSON de antes de que el ETL trajera el cierre: en cobros la subacción ya está
                # homologada; en SCR queda vacío hasta la próxima corrida.
                "Cierre": (cierres[pts["k"][i]] if cierres and "k" in pts
                           else dim["subs"][pts["s"][i]] if proceso == "cobros" else None),
                "Causa": dim["causas"][pts["c"][i]],
                "Resultado gestión": resultados[pts["rg"][i]] if resultados and "rg" in pts else None,
                "Resultado homologado": dim["estados"][pts["e"][i]],
                "Reacción de pago": texto_pago(pts["pg"][i], pm[i]),
                "Fecha último pago": f"{mes_pago:%Y-%m}-{pts['pd'][i]:02d}" if pagado else None,
                "Valor pagado": pts["pv"][i],
                "En mapa": "Sí",
            }

    yield from de_pts(principal["pts"])
    for ruta in sorted(glob.glob(os.path.join(carpeta, "data_*.json"))):
        with open(ruta, encoding="utf-8") as fh:
            yield from de_pts(json.load(fh)["pts"])

    ruta = os.path.join(carpeta, "sin_gps.json")
    if os.path.exists(ruta):
        with open(ruta, encoding="utf-8") as fh:
            for f in json.load(fh)["filas"]:
                yield {
                    "NIC": str(f["NIC"]), "Orden": f["Orden"], "Fecha": f["Fecha"],
                    "Municipio": f["Municipio"], "Barrio": f["Barrio"].split(" | ", 1)[-1],
                    "Brigada": f.get("Brigada homologada", f["Brigada"]), "Cierre": f.get("Cierre"),
                    "Causa": f["Causa"], "Resultado gestión": None,
                    "Resultado homologado": f["Estado"], "Reacción de pago": f["Reacción de pago"],
                    "Fecha último pago": f["Fecha último pago"], "Valor pagado": f["Valor pagado"],
                    "En mapa": "No",
                }


def cuenta(filas: list[dict[str, Any]]) -> list[Any]:
    c = Counter(f["Reacción de pago"] for f in filas)
    tot, si = len(filas), c[MISMO] + c[SIGUIENTE]
    return [tot, c[MISMO], c[SIGUIENTE], si, tot - si, si / tot if tot else 0.0]


def generar(proceso: str, carpeta: str, salida: str) -> None:
    filas = list(_ordenes(proceso, carpeta))
    nombre = "SCR" if proceso == "scr" else "Cobros"
    mes = lambda k: f"{MESES[int(k[5:7]) - 1]} {k[:4]}"
    anio = sorted({f["Fecha"][:4] for f in filas})
    periodo = f"{anio[0]}–{anio[-1]}" if len(anio) > 1 else anio[0]

    wb = Workbook(write_only=True)
    cab_fill, cab_font = PatternFill("solid", fgColor="38764C"), Font(bold=True, color="FFFFFF")
    tot_fill, negrita = PatternFill("solid", fgColor="E0E0E0"), Font(bold=True)

    def hoja(nombre_hoja: str, titulo: str, cab: list[str], datos, anchos: list[int]) -> None:
        ws = wb.create_sheet(nombre_hoja)
        for i, ancho in enumerate(anchos):
            ws.column_dimensions[chr(65 + i)].width = ancho
        ws.freeze_panes = "A4"
        t = WriteOnlyCell(ws, value=titulo)
        t.font = Font(bold=True, size=13)
        ws.append([t])
        ws.append([])
        encabezado = []
        for v in cab:
            c = WriteOnlyCell(ws, value=v)
            c.fill, c.font = cab_fill, cab_font
            c.alignment = Alignment(horizontal="center", wrap_text=True)
            encabezado.append(c)
        ws.append(encabezado)
        for fila in datos:
            es_total = "Total" in fila
            celdas = []
            for v in fila:
                c = WriteOnlyCell(ws, value=v)
                if isinstance(v, float):
                    c.number_format = "0.0%"
                elif isinstance(v, int):
                    c.number_format = "#,##0"
                if es_total:
                    c.font, c.fill = negrita, tot_fill
                celdas.append(c)
            ws.append(celdas)

    n = [14] * len(CAB)
    hoja("Resumen", f"Reacción de pago {nombre} {periodo}", ["Proceso", *CAB],
         [[nombre, *cuenta(filas)]], [12, *n])

    por_mes = defaultdict(list)
    for f in filas:
        por_mes[f["Fecha"][:7]].append(f)
    hoja("Por mes", f"Reacción de pago por mes — {nombre}", ["Mes", *CAB],
         [[mes(k), *cuenta(por_mes[k])] for k in sorted(por_mes)] + [["Total", *cuenta(filas)]],
         [18, *n])

    por_estado = defaultdict(lambda: defaultdict(list))
    for f in filas:
        por_estado[f["Resultado homologado"]][f["Fecha"][:7]].append(f)
    datos = []
    for e in sorted(por_estado):
        datos += [[e, mes(k), *cuenta(por_estado[e][k])] for k in sorted(por_estado[e])]
        datos.append([e, "Total", *cuenta([f for k in por_estado[e] for f in por_estado[e][k]])])
    hoja("Por estado", f"Reacción de pago por estado y mes — {nombre}", ["Resultado homologado", "Mes", *CAB],
         datos, [22, 18, *n])

    por_barrio = defaultdict(list)
    for f in filas:
        por_barrio[(f["Municipio"], f["Barrio"])].append(f)
    hoja("Por barrio", f"Reacción de pago por barrio — {nombre}", ["Municipio", "Barrio", *CAB],
         [[m, b, *cuenta(por_barrio[(m, b)])] for m, b in sorted(por_barrio)], [20, 34, *n])

    detalle = ["NIC", "Orden", "Fecha", "Municipio", "Barrio", "Brigada", "Cierre", "Causa",
               *(["Resultado gestión"] if proceso == "cobros" else []),
               "Resultado homologado", "Reacción de pago", "Fecha último pago", "Valor pagado", "En mapa"]
    filas.sort(key=lambda f: (len(f["NIC"]), f["NIC"], f["Fecha"]))
    hoja("Detalle por NIC", f"Detalle por NIC y orden — {nombre}", detalle,
         ([f[k] for k in detalle] for f in filas),
         [14, 14, 12, 18, 30, 22, 40, 28, *([20] if proceso == "cobros" else []), 16, 18, 14, 14, 9])

    ws = wb.create_sheet("Notas")
    ws.column_dimensions["A"].width = 115
    for texto in [
        "Cómo se calculó",
        "Reacción de pago: el cliente (NIC) pagó en el mismo mes de la orden, el día de la visita o después, "
        "o pagó en el mes siguiente. «Mismo mes» tiene prioridad si se cumplen las dos.",
        "Sin reacción: todo lo demás. Si la balanza del mes siguiente aún no ha llegado (el último mes), "
        "la orden cuenta como sin reacción y puede subir cuando cargue.",
        f"Mismas órdenes que el mapa de {nombre}, más las que no tienen GPS («En mapa» = No). "
        + ("No incluye las órdenes «Sin Clasificar» (cierres sin gestión en terreno)." if proceso == "scr" else ""),
        "Municipio y barrio son los del mapa (corregidos por el GPS de la orden).",
        "Brigada: la brigada homologada. Cierre: la subacción homologada. Causa: la causa homologada. "
        "Resultado homologado: Efectiva, Fallida o Perdida."
        + (" Resultado gestión: el resultado de la gestión de cobro." if proceso == "cobros" else ""),
        f"Generado el {dt.datetime.now():%Y-%m-%d %H:%M} con los datos del ETL.",
    ]:
        c = WriteOnlyCell(ws, value=texto)
        c.alignment = Alignment(wrap_text=True, vertical="top")
        if texto == "Cómo se calculó":
            c.font = Font(bold=True, size=13)
        ws.append([c])

    wb.save(salida)
    print(f"Reporte de reacción de {nombre}: {len(filas):,} órdenes -> {salida}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Genera el reporte de reacción de pago en Excel.")
    parser.add_argument("proceso", nargs="?", choices=["scr", "cobros"], default="scr")
    parser.add_argument("--datos", help="Carpeta con data.json, data_*.json y sin_gps.json")
    parser.add_argument("--salida", help="Ruta del .xlsx a generar")
    args = parser.parse_args()
    generar(args.proceso, args.datos or f"Frontend/dashboard/public/{args.proceso}",
            args.salida or f"Reaccion_Pago_{args.proceso.upper()}.xlsx")
