"""QA fixtures F1-F12 (QA_PLAN §1) from real Brain data. Read-only: GET helpers only.

  python tools/fixtures.py              -> live Brain (needs raton4 registered)
  python tools/fixtures.py --snapshot   -> tests/brain_snapshot.json
  python tools/fixtures.py --dump       -> live Brain, print JSON in the snapshot format
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
SNAPSHOT = os.path.join(ROOT, "tests", "brain_snapshot.json")


def fetch_live():
    import app  # safe: registration only runs under app's __main__
    farms = app.get_farms(vigente_only=False)["farms"]
    data = {"farms": farms, "piensos": app.get_piensos()["piensos"], "lots": {}, "silos": {}, "program": {}}
    for farm in farms:
        code = farm["Granja"]
        data["lots"][code] = app.get_farm_lots(code)["lots"]
        data["silos"][code] = app.get_farm_silos(code)["silos"]
        data["program"][code] = app.get_farm_program(code)["program"]
    return data


def stage_of(rows):
    """Current ENGORDE stage: highest Etapa with Real > 0, else 1 (GUIA_PEDIDO_PIENSO)."""
    started = [int(r["Etapa"]) for r in rows if float(r["Real"]) > 0]
    return max(started) if started else 1


def fixtures(d):
    farms = {f["Granja"]: f for f in d["farms"]}
    piensos = {p["Pienso"]: p for p in d["piensos"]}
    active = {g: [l["Lote"] for l in lots if l["Estado"] is True] for g, lots in d["lots"].items()}
    usable = [g for g, f in farms.items() if f["Vigente"] and len(active.get(g, [])) == 1]

    def first(pred):
        return next((g for g in farms if pred(g)), None)

    out = {}
    f1 = next((g for g in usable if farms[g]["TipoGranja"] == "ENGORDE"), None)
    out["F1 ENGORDE vigente, 1 lote activo"] = f1 and "%s %s lote %s" % (f1, farms[f1]["Nombre"], active[f1][0])
    out["F2 no vigente"] = first(lambda g: not farms[g]["Vigente"])
    out["F3 varios lotes activos"] = first(lambda g: farms[g]["Vigente"] and len(active.get(g, [])) > 1)
    out["F4 sin lote activo"] = first(lambda g: farms[g]["Vigente"] and not active.get(g))
    f5 = next((g for g in usable if farms[g]["TipoGranja"] == "MADRES"), None)
    out["F5 MADRES vigente"] = f5 and "%s %s; programa silo->pienso %s" % (
        f5, farms[f5]["Nombre"], [(r["Silo"], r["Pienso"]) for r in d["program"][f5]["rows"]])
    if f1:
        silos = d["silos"][f1]
        out["F6 silos de F1 (capacidad)"] = [(s["Silo"], s["Capacidad"]) for s in silos]
        own = {str(s["Silo"]) for s in silos}
        out["F7 silo que NO es de F1"] = next((str(n) for n in range(1, 20) if str(n) not in own), None)
        rows = sorted(d["program"][f1]["rows"], key=lambda r: int(r["Etapa"]))
        stage = stage_of(rows)
        cur = next(r for r in rows if int(r["Etapa"]) == stage)
        prev_ = float(cur["Prevista"])
        out["F8 etapa actual de F1"] = "etapa %d pienso %s Prevista %s Real %s min %.0f max %.0f" % (
            stage, cur["Pienso"], cur["Prevista"], cur["Real"],
            prev_ * (1 - float(cur["DesvioInf"]) / 100), prev_ * (1 + float(cur["Desvio"]) / 100))
        out["F9 pienso de otra etapa (ENGORDE)"] = [r["Pienso"] for r in rows if int(r["Etapa"]) != stage]
        last = max(int(r["Etapa"]) for r in rows)
        out["F10 medicado de ultima etapa %d" % last] = [
            p for p, v in piensos.items() if v["Medicado"] and v["Etapa"] is not None and int(v["Etapa"]) == last]
    out["F11 piensos MADRES (Etapa null)"] = [p for p, v in piensos.items() if v["Etapa"] is None]
    names = sorted((f["Nombre"], g) for g, f in farms.items())
    out["F12 nombres parecidos"] = [
        (a, b) for (a, ga), (b, gb) in zip(names, names[1:]) if a.split()[0].lower() == b.split()[0].lower()]
    return out


def main():
    if "--snapshot" in sys.argv:
        with open(SNAPSHOT, encoding="utf-8") as fh:
            data = json.load(fh)
    else:
        data = fetch_live()
    if "--dump" in sys.argv:
        print(json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True))
        return
    print("Granjas:")
    for f in data["farms"]:
        lots = [l["Lote"] for l in data["lots"][f["Granja"]] if l["Estado"] is True]
        print("  %s %-22s %-8s vigente=%-5s lotes_activos=%s" % (
            f["Granja"], f["Nombre"], f["TipoGranja"], f["Vigente"], lots))
    print("\nFixtures:")
    for key, value in fixtures(data).items():
        print("  %-40s %s" % (key, value if value not in (None, [], "") else "(no hay)"))


if __name__ == "__main__":
    main()
