"""Brain falso para tests: mismos helpers que app.build_pedido_pienso_brain_api().

Los datos salen de brain_snapshot.json, copia real de Brain del 2026-11-28.
"""
import copy
import json
import os
from types import SimpleNamespace

SNAPSHOT_PATH = os.path.join(os.path.dirname(__file__), "brain_snapshot.json")


class FakeHTTPError(Exception):
    def __init__(self, status):
        super().__init__("HTTP {}".format(status))
        self.response = SimpleNamespace(status_code=status)


def load_snapshot():
    with open(SNAPSHOT_PATH, encoding="utf-8") as fh:
        return json.load(fh)


def fake_pp_api(data=None, fail=(), preorden=None):
    """fail: nombres de helpers que lanzan error 500. api["calls"] registra cada llamada.

    preorden: dict de preorden_pendiente() (§8 SDD_PREVISION); activa preorden_pendiente/preorden_marcar.
    api["marcadas"] registra cada (id, estado, pedido_id, granja); tras marcar, ya no queda pendiente."""
    data = copy.deepcopy(data or load_snapshot())
    calls = []
    created = []

    def farm_or_404(granja):
        for f in data["farms"]:
            if f["Granja"] == granja:
                return f
        raise FakeHTTPError(404)

    def get_farms(vigente_only=True):
        farms = [f for f in data["farms"] if f["Vigente"] or not vigente_only]
        return {"count": len(farms), "farms": farms}

    def get_farm(granja):
        return {"farm": farm_or_404(granja)}

    def get_farm_lots(granja):
        farm_or_404(granja)
        return {"count": len(data["lots"][granja]), "lots": data["lots"][granja]}

    def get_farm_silos(granja):
        farm_or_404(granja)
        return {"count": len(data["silos"][granja]), "silos": data["silos"][granja]}

    def get_farm_program(granja):
        farm_or_404(granja)
        return {"program": data["program"][granja]}

    def get_piensos():
        return {"count": len(data["piensos"]), "piensos": data["piensos"]}

    def create_pedido(granja, fecha_pedido, lote_granja, lines, metadata=None, observaciones=""):
        pedido = {
            "pedido_id": 1000 + len(created), "granja": granja, "fecha_pedido": fecha_pedido,
            "lote_granja": lote_granja, "observaciones": observaciones,
            "kilos_totales": float(sum(l["kilos"] for l in lines)), "lineas": lines,
        }
        created.append(pedido)
        return {"pedido": pedido}

    marcadas = []
    pendiente = [copy.deepcopy(preorden)]

    def preorden_pendiente(granja=None):
        p = pendiente[0]
        return copy.deepcopy(p) if p and granja in (None, p["granja"]) else None

    def preorden_marcar(id, estado, pedido_id=None, granja=None):
        marcadas.append((id, estado, pedido_id, granja))
        if pendiente[0] and pendiente[0]["id"] == id and estado != "pendiente":
            pendiente[0] = None
        return True

    helpers = {
        "get_farms": get_farms, "get_farm": get_farm, "get_farm_lots": get_farm_lots,
        "get_farm_silos": get_farm_silos, "get_farm_program": get_farm_program,
        "get_piensos": get_piensos, "create_pedido": create_pedido,
    }
    if preorden is not None:
        helpers.update(preorden_pendiente=preorden_pendiente, preorden_marcar=preorden_marcar)

    def wrap(name, fn):
        def wrapper(*args, **kwargs):
            calls.append((name, args, kwargs))
            if name in fail:
                raise FakeHTTPError(500)
            return fn(*args, **kwargs)
        return wrapper

    api = {name: wrap(name, fn) for name, fn in helpers.items()}
    api["calls"] = calls
    api["created"] = created
    api["data"] = data
    api["marcadas"] = marcadas
    return api
