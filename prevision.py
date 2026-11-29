"""Prevision de pienso: estima lo que queda en los silos y prepara una pre-orden antes de que se vacien.

Contrato en docs/SDD_PREVISION.md §5-§8. Funciones puras (datos ya cargados, testables sin red ni SQLite)
mas I/O fino sobre el SQLite del UNO Q. P0 congela las firmas; P1-P3 las implementan.
Nunca crea pedidos en Brain: solo el agente PedidoPienso, tras el "si" del granjero (I6).
"""
import json
import sqlite3

from insights import _rows

ESTADOS = ("pendiente", "aceptada", "descartada", "caducada")


def consumo_diario(granja):
    """kg/dia de la granja: insights.lote(...)["kg_dia"]. None si madres, sin lote o varios lotes (D5)."""
    raise NotImplementedError("P1")


def estoque_hoy(puntos, entregas, kg_dia, ahora):
    """{silo: kg} hoy: ultimo punto manual + entregas con fecha_entrega posterior al punto y <= hoy
    - kg_dia * dias desde el punto * (capacidad_silo / capacidad_total). Nunca < 0.
    Silo sin punto manual -> None (la granja queda "sin datos" y no alerta)."""
    raise NotImplementedError("P1")


def plazo_entrega(ahora):
    """Dias hasta la entrega: pp_rules.fecha_entrega(ahora) - hoy."""
    raise NotImplementedError("P1")


def dias_hasta_vacio(total_kg, kg_dia):
    """total_kg / kg_dia."""
    raise NotImplementedError("P1")


def debe_alertar(dias_vacio, plazo):
    """dias_vacio <= plazo + 1 dia de margen (D3)."""
    raise NotImplementedError("P1")


def serie_14d(total_kg, kg_dia, entregas_futuras, ahora):
    """[{"fecha", "kg"}] de los proximos 14 dias, para el grafico del BI."""
    raise NotImplementedError("P1")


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
