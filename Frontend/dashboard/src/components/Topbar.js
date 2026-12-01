"use client";

import React from "react";
import { AlertTriangle, ChevronDown, Download, HandCoins, Moon, RefreshCw, Sun } from "lucide-react";

import { useTheme } from "@/lib/theme";
import FiltroPildora from "@/components/FiltroPildora";
import FiltroUbicacion from "@/components/FiltroUbicacion";

/**
 * Cuántos días tienen los datos que se están viendo.
 *
 * Se mide contra `meta.generated` —cuándo los generó el ETL— y no contra el
 * último refresco: pulsar el botón y que diga «actualizado hace 1 minuto» sería
 * mentir, porque las cifras pueden seguir siendo de hace una semana. La pregunta
 * que se responde aquí es «¿esto está viejo?», no «¿cuándo pregunté?».
 *
 * `alerta` se enciende a partir del segundo día: un aviso permanente deja de
 * avisar.
 */
function edadDeLosDatos(generated) {
  if (!generated) return null;
  const gen = new Date(`${generated}T00:00:00`);
  if (isNaN(gen.getTime())) return null;

  const hoy = new Date();
  hoy.setHours(0, 0, 0, 0);
  const dias = Math.round((hoy.getTime() - gen.getTime()) / 86400000);
  const exacta = gen.toLocaleDateString("es-CO", {
    day: "numeric",
    month: "long",
    year: "numeric"
  });

  if (dias <= 0) return { txt: "Hoy", exacta, alerta: false };
  if (dias === 1) return { txt: "Ayer", exacta, alerta: false };
  return { txt: `Hace ${dias} días`, exacta, alerta: true };
}

/** «2026-01-01» → «01 ene». Para el contexto de la barra, donde el año sobra. */
function diaCorto(iso) {
  if (!iso) return "";
  const d = new Date(`${iso}T00:00:00`);
  if (isNaN(d.getTime())) return iso;
  return d.toLocaleDateString("es-CO", { day: "2-digit", month: "short" }).replace(".", "");
}

export default function Topbar({
  st,
  dim,
  avail,
  onFilterChange,
  onReset,
  onBarrios,
  availableMonths,
  loadingMonths = [],
  onRefresh,
  refreshing = false,
  refreshResult = null,
  proceso = "scr",
  onProceso
}) {
  const { theme, toggle } = useTheme();
  const esCobros = proceso === "cobros";

  const [monthsOpen, setMonthsOpen] = React.useState(false);
  const mesesRef = React.useRef(null);

  const monthName = (key) => key.split(" de ")[0];
  const activeMonths = st.months || [];
  const totalMonths = availableMonths.length;
  const activeOrdered = availableMonths.filter((m) => activeMonths.includes(m.key));
  const activeCount = activeOrdered.length;
  const allActive = totalMonths > 0 && activeCount === totalMonths;

  let monthSummary;
  if (allActive || activeCount === 0) {
    monthSummary = "Todos los meses";
  } else if (activeCount <= 2) {
    monthSummary = activeOrdered.map((m) => monthName(m.key)).join(" · ");
  } else {
    monthSummary = `${monthName(activeOrdered[0].key)} – ${monthName(activeOrdered[activeCount - 1].key)}`;
  }

  const toggleMonth = (key) => {
    const isActive = activeMonths.includes(key);
    if (isActive) {
      if (activeCount <= 1) return; // nunca dejar cero meses
      onFilterChange("months", activeMonths.filter((x) => x !== key));
    } else {
      onFilterChange("months", [...activeMonths, key]);
    }
  };

  const shortcutLabel = allActive ? "Solo el último" : "Todos";
  const applyShortcut = () => {
    if (allActive) {
      const last = availableMonths[totalMonths - 1];
      if (last) onFilterChange("months", [last.key]);
    } else {
      onFilterChange("months", availableMonths.map((m) => m.key));
    }
  };

  // El desplegable de meses es multi-selección, así que conserva su propia lista
  // de casillas; solo el disparador se viste de píldora como los demás.
  React.useEffect(() => {
    if (!monthsOpen) return;
    const fuera = (e) => {
      if (!mesesRef.current?.contains(e.target)) setMonthsOpen(false);
    };
    const esc = (e) => e.key === "Escape" && setMonthsOpen(false);
    document.addEventListener("mousedown", fuera, true);
    document.addEventListener("keydown", esc);
    return () => {
      document.removeEventListener("mousedown", fuera, true);
      document.removeEventListener("keydown", esc);
    };
  }, [monthsOpen]);

  // Los meses solo cuentan como filtro puesto si no son los de arranque: el
  // tablero abre con el mes en curso y marcarlo cada sesión sería ruido.
  const mesesPorDefecto = React.useMemo(() => {
    const reciente = availableMonths.find((m) => m.recent);
    return reciente ? [reciente.key] : availableMonths.map((m) => m.key);
  }, [availableMonths]);
  const mesesPuestos =
    activeCount > 0 &&
    (activeCount !== mesesPorDefecto.length ||
      !mesesPorDefecto.every((k) => activeMonths.includes(k)));

  // Solo se ofrecen las opciones que el resto de filtros deja con datos: elegir
  // una que devuelve cero órdenes no le sirve a nadie.
  const opcionesDe = (nombres, disponibles) =>
    nombres
      .map((texto, i) => ({ valor: i, texto }))
      .filter((o) => disponibles.has(o.valor));

  const hayFiltros =
    st.zona !== "" || st.muni !== "" || st.corr !== "" || st.brig !== "" || st.tipo !== "" ||
    st.act !== "" || st.gest !== "" || mesesPuestos || st.barrios?.length > 0 ||
    st.causaSel != null || !st.est.every(Boolean) || st.efOcultas.length > 0 || st.hotspot !== 60 ||
    st.minOrders !== (esCobros ? 1 : 10);

  // Qué reporte se está armando ("operativo" / "reaccion"), en qué fase va y hace cuánto:
  // Cobros tarda minutos y sin esto el usuario no sabe si el botón hizo algo.
  const [exportando, setExportando] = React.useState("");
  const [fase, setFase] = React.useState("");
  const [segundos, setSegundos] = React.useState(0);
  const [errorExport, setErrorExport] = React.useState("");
  const [listo, setListo] = React.useState(false);
  React.useEffect(() => {
    if (!exportando) return;
    const inicio = Date.now();
    const reloj = setInterval(() => setSegundos(Math.floor((Date.now() - inicio) / 1000)), 1000);
    return () => clearInterval(reloj);
  }, [exportando]);
  React.useEffect(() => {
    if (!listo) return;
    const t = setTimeout(() => setListo(false), 5000);
    return () => clearTimeout(t);
  }, [listo]);

  // El backend responde 202 mientras arma el libro: Cobros tarda minutos.
  // `tipo`: "operativo" o "reaccion" (reacción de pago por mes, estado, barrio y NIC).
  const descargarReporte = async (tipo, archivo) => {
    const api = process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8000";
    const url = `${api}/api/v1/reportes/${proceso}?tipo=${tipo}`;
    setExportando(tipo);
    setSegundos(0);
    setFase("Generando");
    setErrorExport("");
    setListo(false);
    try {
      let res = await fetch(url);
      while (res.status === 202) {
        await new Promise((listo) => setTimeout(listo, 5000));
        res = await fetch(url);
      }
      if (!res.ok) {
        const cuerpo = await res.json().catch(() => null);
        throw new Error(cuerpo?.detail || `El servidor respondió ${res.status}`);
      }
      setFase("Descargando");
      const blob = URL.createObjectURL(await res.blob());
      const enlace = document.createElement("a");
      enlace.href = blob;
      enlace.download = `${archivo}_${proceso.toUpperCase()}.xlsx`;
      enlace.click();
      URL.revokeObjectURL(blob);
      setListo(true);
    } catch (err) {
      setErrorExport(err.message || "No se pudo generar el reporte");
    } finally {
      setExportando("");
    }
  };

  const edad = edadDeLosDatos(st.generated);
  const estadoRefresco =
    refreshResult === "error" ? "No se pudo actualizar" : edad?.txt || "";

  return (
    <header id="top">
      {/* Una sola fila: identidad, filtros y utilidades. */}
      <div className="hd-id">
        <select
          className="hd-badge hd-proceso"
          value={proceso}
          onChange={(e) => onProceso?.(e.target.value)}
          title="Cambiar proceso"
        >
          <option value="scr">SCR</option>
          <option value="cobros">COBROS</option>
        </select>
        <div className="hd-title">
          <b>Centro operativo</b>
          <span>ISES · Air-E</span>
        </div>

        <div className="hd-ctx">
          {(st.contexto ? st.contexto.barrios : dim.barrios.length).toLocaleString("es-CO")} barrios ·{" "}
          {(st.contexto ? st.contexto.gestores : dim.tecs.length).toLocaleString("es-CO")} {esCobros ? "gestores" : "técnicos"} ·{" "}
          {diaCorto(st.contexto ? st.contexto.desde : st.fechaMin)} – {diaCorto(st.contexto ? st.contexto.hasta : st.fechaMax)}
        </div>

        {/* Los filtros van en esta misma fila: como píldoras ya no necesitan una
            franja propia, y separarlos partía el header en dos. Cada una lleva
            dentro su estado, así que tampoco hay fila de chips aparte. */}
        <div className="hd-filtros">
          <FiltroUbicacion
            st={st}
            dim={dim}
            avail={avail}
            onFilterChange={onFilterChange}
            onBarrios={onBarrios}
          />
          <FiltroPildora
            etiqueta={esCobros ? "Plan" : "Brigada"}
            valor={st.brig}
            opciones={opcionesDe(dim.brigs, avail.brig)}
            onElegir={(v) => onFilterChange("brig", v)}
            vacio={esCobros
              ? `Todos los planes (${avail.brig.size})`
              : `Todas las brigadas (${avail.brig.size})`}
          />
          <FiltroPildora
            etiqueta={esCobros ? "Gestión" : "Tipo OS"}
            valor={st.tipo}
            opciones={opcionesDe(dim.tipos, avail.tipo)}
            onElegir={(v) => onFilterChange("tipo", v)}
            vacio={esCobros
              ? `Todas las gestiones (${avail.tipo.size})`
              : `Todos los tipos (${avail.tipo.size})`}
          />
          {dim.gests && dim.gests.length > 0 && (
            <FiltroPildora
              etiqueta="Resultado gestión"
              valor={st.gest}
              opciones={opcionesDe(dim.gests, avail.gest)}
              onElegir={(v) => onFilterChange("gest", v)}
              vacio={`Todos los resultados (${avail.gest.size})`}
            />
          )}
          {!esCobros && dim.acts && dim.acts.length > 0 && (
            <FiltroPildora
              etiqueta="Actividad"
              valor={st.act}
              opciones={opcionesDe(dim.acts, avail.act)}
              onElegir={(v) => onFilterChange("act", v)}
              vacio={`Todas las actividades (${avail.act.size})`}
            />
          )}

          <div className="hd-f" ref={mesesRef}>
            <button
              type="button"
              className={`hd-pill ${mesesPuestos ? "on" : ""}`}
              aria-haspopup="dialog"
              aria-expanded={monthsOpen}
              onClick={() => setMonthsOpen((v) => !v)}
            >
              <span className="hd-pill-k">Meses</span>
              <span className="hd-pill-v">: {monthSummary}</span>
              <span className="hd-pill-n">{activeCount}/{totalMonths}</span>
              <span className="hd-pill-ic" aria-hidden="true">
                <ChevronDown size={13} strokeWidth={2.4} />
              </span>
            </button>

            {monthsOpen && (
              <div className="mm-pop">
                <div className="mm-head">
                  <span className="mm-title">Selecciona meses</span>
                  <button type="button" className="mm-all" onClick={applyShortcut}>
                    {shortcutLabel}
                  </button>
                </div>

                <div className="mm-grid">
                  {availableMonths.map((m) => {
                    const on = activeMonths.includes(m.key);
                    const isLoading = loadingMonths.includes(m.key);
                    return (
                      <label
                        key={m.key}
                        className={`mm-item ${on ? "on" : ""}`}
                        title={m.recent ? "Mes en curso" : isLoading ? "Descargando…" : undefined}
                      >
                        <input
                          type="checkbox"
                          checked={on}
                          onChange={() => toggleMonth(m.key)}
                        />
                        <span className="mm-name">{monthName(m.key)}</span>
                        {isLoading ? (
                          <span className="mm-spin" aria-label="Descargando" />
                        ) : (
                          <span className="mm-n">
                            {(m.n || 0).toLocaleString("es-CO")}
                          </span>
                        )}
                      </label>
                    );
                  })}
                </div>
              </div>
            )}
          </div>

          {hayFiltros && (
            <button type="button" className="hd-clear" onClick={onReset}>
              Limpiar
            </button>
          )}
        </div>

        {estadoRefresco && (
          <span
            className={`hd-fresh ${
              refreshResult === "error" || edad?.alerta ? "warn" : ""
            }`}
            title={edad ? `Datos generados el ${edad.exacta}` : undefined}
            aria-live="polite"
          >
            {(refreshResult === "error" || edad?.alerta) && (
              <AlertTriangle size={14} strokeWidth={2.2} aria-hidden="true" />
            )}
            {estadoRefresco}
          </span>
        )}

        {(exportando || errorExport || listo) && (
          <span
            className={`hd-fresh ${errorExport ? "warn" : ""}`}
            title={errorExport || (exportando ? "El servidor arma el libro y lo descarga solo al terminar" : undefined)}
            role="status"
            aria-live="polite"
          >
            {errorExport ? (
              "No se pudo generar el Excel"
            ) : listo ? (
              "Excel descargado"
            ) : (
              <>
                <span className="mm-spin" aria-hidden="true" />
                {fase} {exportando === "reaccion" ? "reacción de pago" : "reporte"} ·{" "}
                {Math.floor(segundos / 60)}:{String(segundos % 60).padStart(2, "0")}
                {/* Medido: SCR ~3 min, Cobros ~6 min la primera vez del día; luego sale de caché. */}
                <span className="hd-fresh-nota">puede tardar hasta {esCobros ? 6 : 3} min</span>
              </>
            )}
          </span>
        )}

        <button
          type="button"
          className="hd-ico"
          onClick={() => descargarReporte("operativo", "Reporte_Operativo")}
          disabled={!!exportando}
          aria-busy={exportando === "operativo"}
          aria-label={`Descargar reporte de ${esCobros ? "Cobros" : "SCR"} en Excel`}
          title="Descargar reporte en Excel"
        >
          {exportando === "operativo" ? (
            <span className="mm-spin" aria-hidden="true" />
          ) : (
            <Download size={16} strokeWidth={2.2} aria-hidden="true" />
          )}
        </button>

        <button
          type="button"
          className="hd-ico"
          onClick={() => descargarReporte("reaccion", "Reaccion_Pago")}
          disabled={!!exportando}
          aria-busy={exportando === "reaccion"}
          aria-label={`Descargar reacción de pago de ${esCobros ? "Cobros" : "SCR"} en Excel`}
          title="Descargar reacción de pago en Excel (por mes, estado, barrio y NIC)"
        >
          {exportando === "reaccion" ? (
            <span className="mm-spin" aria-hidden="true" />
          ) : (
            <HandCoins size={16} strokeWidth={2.2} aria-hidden="true" />
          )}
        </button>

        {onRefresh && (
          <button
            type="button"
            className="hd-ico"
            onClick={onRefresh}
            disabled={refreshing}
            aria-label="Actualizar datos"
            title="Actualizar información"
          >
            <span
              className={`refresh-ic ${refreshing ? "spinning" : ""}`}
              aria-hidden="true"
            >
              <RefreshCw size={16} strokeWidth={2.2} />
            </span>
          </button>
        )}

        <button
          type="button"
          className="hd-ico"
          onClick={toggle}
          aria-pressed={theme === "light"}
          aria-label={theme === "light" ? "Cambiar a tema oscuro" : "Cambiar a tema claro"}
          title={theme === "light" ? "Cambiar a tema oscuro" : "Cambiar a tema claro"}
        >
          <span aria-hidden="true">
            {theme === "light" ? <Sun size={16} strokeWidth={2.2} /> : <Moon size={16} strokeWidth={2.2} />}
          </span>
        </button>
      </div>
    </header>
  );
}
