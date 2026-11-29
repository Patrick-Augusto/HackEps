"""Prevision de pienso: estima lo que queda en los silos y prepara una pre-orden antes de que se vacien.

Contrato en docs/SDD_PREVISION.md §5-§8. Funciones puras (datos ya cargados, testables sin red ni SQLite)
mas I/O fino sobre el SQLite del UNO Q. P0 congela las firmas; P1-P3 las implementan.
Nunca crea pedidos en Brain: solo el agente PedidoPienso, tras el "si" del granjero (I6).
"""
import json
import sqlite3
from datetime import datetime, timedelta

from insights import _rows, pedidos_reloj
from PedidoPienso.pp_rules import fecha_entrega

ESTADOS = ("pendiente", "aceptada", "descartada", "caducada")


def _dia(fecha):
    return datetime.strptime(fecha, "%Y%m%d").date()


def consumo_diario(granja):
    """kg/dia de la granja (un dict de insights.granjas): info["kg_dia"] de insights.lote.
    None si madres, sin lote o varios lotes (D5): lote() solo da kg_dia con un unico lote con consumo."""
    return (granja.get("info") or {}).get("kg_dia")


def estoque_hoy(puntos, entregas, kg_dia, ahora):
    """{silo: kg} hoy: ultimo punto manual + entregas con fecha_entrega posterior al punto y <= hoy
    - kg_dia * dias desde el punto * (capacidad_silo / capacidad_total). Nunca < 0.
    Silo sin punto manual -> None (la granja queda "sin datos" y no alerta).

    puntos: [{"silo", "capacidad", "ts", "kg"}], un elemento por silo (ts/kg None sin punto; ver ultimos_puntos).
    entregas: [{"fecha_entrega" YYYYMMDD, "silos": {silo: kg}}] (insights.pedidos_reloj "entregas").
    ahora: hora local naive (como pp_rules); ts epoch se pasa a hora local."""
    cap_total = sum(float(p["capacidad"] or 0) for p in puntos)
    hoy = ahora.strftime("%Y%m%d")
    out = {}
    for p in puntos:
        if p["ts"] is None:
            out[p["silo"]] = None
            continue
        desde = datetime.fromtimestamp(p["ts"])
        llega = sum(float(e["silos"].get(p["silo"]) or 0) for e in entregas
                    if desde.strftime("%Y%m%d") < e["fecha_entrega"] <= hoy)
        dias = max(0.0, (ahora - desde).total_seconds() / 86400)
        cuota = float(p["capacidad"] or 0) / cap_total if cap_total else 0.0
        out[p["silo"]] = max(0.0, float(p["kg"]) + llega - kg_dia * dias * cuota)
    return out


def plazo_entrega(ahora):
    """Dias hasta la entrega: pp_rules.fecha_entrega(ahora) - hoy."""
    return (_dia(fecha_entrega(ahora)) - ahora.date()).days


def dias_hasta_vacio(total_kg, kg_dia):
    """total_kg / kg_dia."""
    return total_kg / kg_dia


def debe_alertar(dias_vacio, plazo):
    """dias_vacio <= plazo + 1 dia de margen (D3)."""
    return dias_vacio <= plazo + 1


def serie_14d(total_kg, kg_dia, entregas_futuras, ahora):
    """[{"fecha", "kg"}] de los proximos 14 dias (hoy incluido, fecha ISO), para el grafico del BI.
    Cada dia: lo de ayer - kg_dia (nunca < 0) + lo que llega ese dia. Las entregas de hoy ya estan en total_kg."""
    hoy, kg, out = ahora.date(), float(total_kg), []
    for i in range(14):
        dia = hoy + timedelta(days=i)
        if i:
            kg = max(0.0, kg - kg_dia) + sum(sum(e["silos"].values()) for e in entregas_futuras
                                             if e["fecha_entrega"] == dia.strftime("%Y%m%d"))
        out.append({"fecha": dia.isoformat(), "kg": round(kg, 1)})
    return out


def en_camino(entregas, ahora):
    """I9 (parte del reloj): hay un pedido con fecha_entrega >= hoy. La pre-orden aceptada la mira P3."""
    return any(e["fecha_entrega"] >= ahora.strftime("%Y%m%d") for e in entregas)


def entregas_reloj(granja, db=None):
    """Entregas de los pedidos del reloj de la granja (turns), sin repetir pedido_id."""
    return [e for p in pedidos_reloj(granja, db) for e in p["entregas"] if e["granja"] == granja]


def ultimos_puntos(granja, db=None):
    """Por silo del snapshot: capacidad + ultimo punto manual del panel (ts/kg None si no hay)."""
    return _rows("SELECT s.silo, s.capacidad, n.ts, n.kg FROM silos s LEFT JOIN silo_nivel n ON n.rowid = "
                 "(SELECT rowid FROM silo_nivel WHERE granja = s.granja AND silo = s.silo AND origen = 'manual' "
                 "ORDER BY ts DESC LIMIT 1) WHERE s.granja = ? ORDER BY s.silo", (granja,), db)


def preorden(granja, estoque, kg_dia, info_validacion):
    """{"lineas", "kilos"} o None. kg = ceil(kg_dia * 7 / 100) * 100, minimo 5000 (D4);
    techo = min(espacio libre el dia de entrega, maximo de la etapa, 27000); techo < 5000 -> None.
    Pienso y etapa de validate_pedido(...)["info"]; sugerencia con 2 lineas -> None.
    Reparto: silo con mas espacio primero. Debe pasar pp_rules.validate_pedido; si no -> None."""
    raise NotImplementedError("P2")


def verificar(ahora, brain_api, db):
    """Job de alerta (§7): por granja elegible con nivel, calcula estoque/dias/plazo; fuera de 08-21 (Madrid),
    con pedido en camino (I9) o con fila en alerta(dia, granja) no alerta. Si debe_alertar: pre-orden
    (reusa la pendiente si aun valida), reserva alerta (I7), create_reminder; error claro -> borra la reserva.
    Devuelve [resultado por granja]. Nunca crea pedidos."""
    raise NotImplementedError("P3")


def preorden_pendiente(db):
    """La pre-orden pendiente mas urgente (menor dias_hasta_vacio) o None.

    Contrato congelado (§8): {"id", "granja", "nombre", "lineas", "kilos", "dias_hasta_vacio"}."""
    r = _rows("SELECT p.id, p.granja, f.nombre, p.lineas, p.kilos, p.dias_hasta_vacio FROM preorden p "
              "LEFT JOIN farms f ON f.granja = p.granja WHERE p.estado = 'pendiente' "
              "ORDER BY p.dias_hasta_vacio IS NULL, p.dias_hasta_vacio, p.ts DESC LIMIT 1", db=db)
    return dict(r[0], lineas=json.loads(r[0]["lineas"])) if r else None


def preorden_marcar(db, id, estado, pedido_id=None):
    """Cambia el estado de una pre-orden (y guarda pedido_id si viene). True si existia."""
    if estado not in ESTADOS:
        raise ValueError("estado invalido: %r" % (estado,))
    with sqlite3.connect(db, timeout=5) as con:
        cur = con.execute("UPDATE preorden SET estado = ?, pedido_id = COALESCE(?, pedido_id) WHERE id = ?",
                          (estado, None if pedido_id is None else str(pedido_id), id))
    con.close()
    return cur.rowcount > 0
