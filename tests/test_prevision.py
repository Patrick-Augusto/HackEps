"""Prevision de pienso (docs/SDD_PREVISION.md §10). P0: I/O de pre-ordenes; el resto espera a P1-P3."""
import json
import os
import sqlite3
import tempfile
import unittest

import prevision
from tests.fakes import fake_pp_api
from tools.unoq.collector import SCHEMA

LINEAS = [{"Silo": "1", "Pienso": "CC-21", "Kilos": "5000"}]


class PreordenIOTest(unittest.TestCase):
    def setUp(self):
        self.db = os.path.join(tempfile.mkdtemp(), "t.db")
        with sqlite3.connect(self.db) as con:
            con.executescript(SCHEMA)
            con.execute("INSERT INTO farms VALUES ('0001', 'Los Almendros', 'LLEIDA', 'ENGORDE', 1)")
            con.executemany("INSERT INTO preorden (ts, granja, lineas, kilos, dias_hasta_vacio, estado) "
                            "VALUES (?,?,?,?,?,?)",
                            [(1, "0001", json.dumps(LINEAS), 5000, 3.0, "pendiente"),
                             (2, "0001", json.dumps(LINEAS), 5000, 1.8, "pendiente"),
                             (3, "0002", "[]", 6000, 0.5, "descartada"),
                             (4, "0002", "[]", 6000, None, "pendiente")])
        con.close()

    def test_schema_crea_tablas(self):
        with sqlite3.connect(self.db) as con:
            names = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            con.execute("INSERT INTO alerta (dia, granja, ts) VALUES ('2026-11-29', '0001', 1)")
            with self.assertRaises(sqlite3.IntegrityError):  # I7: uno por granja y dia
                con.execute("INSERT INTO alerta (dia, granja, ts) VALUES ('2026-11-29', '0001', 2)")
        con.close()
        self.assertLessEqual({"silo_nivel", "preorden", "alerta"}, names)

    def test_pendiente_mas_urgente_con_contrato_congelado(self):
        p = prevision.preorden_pendiente(self.db)
        self.assertEqual(p, {"id": 2, "granja": "0001", "nombre": "Los Almendros", "lineas": LINEAS,
                             "kilos": 5000, "dias_hasta_vacio": 1.8})

    def test_marcar(self):
        self.assertTrue(prevision.preorden_marcar(self.db, 2, "aceptada", 1234))
        self.assertEqual(prevision.preorden_pendiente(self.db)["id"], 1)
        prevision.preorden_marcar(self.db, 1, "descartada")
        p = prevision.preorden_pendiente(self.db)
        self.assertEqual((p["id"], p["nombre"], p["dias_hasta_vacio"]), (4, None, None))  # NULL al final
        prevision.preorden_marcar(self.db, 4, "caducada")
        self.assertIsNone(prevision.preorden_pendiente(self.db))
        with sqlite3.connect(self.db) as con:
            self.assertEqual(con.execute("SELECT estado, pedido_id FROM preorden WHERE id = 2").fetchone(),
                             ("aceptada", "1234"))
        con.close()
        self.assertFalse(prevision.preorden_marcar(self.db, 99, "caducada"))
        with self.assertRaises(ValueError):
            prevision.preorden_marcar(self.db, 1, "creada")

    def test_sin_base(self):
        self.assertIsNone(prevision.preorden_pendiente(os.path.join(tempfile.mkdtemp(), "no.db")))

    def test_fake_api(self):
        self.assertNotIn("preorden_pendiente", fake_pp_api())
        api = fake_pp_api(preorden={"id": 7, "granja": "0001", "nombre": "Los Almendros", "lineas": LINEAS,
                                    "kilos": 5000, "dias_hasta_vacio": 1.8})
        self.assertEqual(api["preorden_pendiente"]()["id"], 7)
        api["preorden_marcar"](7, "descartada")
        self.assertIsNone(api["preorden_pendiente"]())
        self.assertEqual(api["marcadas"], [(7, "descartada", None)])


class PrevisionPendienteTest(unittest.TestCase):
    @unittest.skip("P1")
    def test_estoque(self):
        """punto manual + entrega + consumo, reparto por capacidad, nunca negativo, sin punto -> sin datos"""

    @unittest.skip("P1")
    def test_alerta_umbral(self):
        """ejemplo §6: 600 kg no alerta, 200 kg alerta; viernes por la tarde alarga el plazo"""

    @unittest.skip("P2")
    def test_preorden(self):
        """5000 kg de CC-21 en el silo 1 (§6); etapa sin espacio -> None con motivo; multi-lote/madres no elegibles"""

    @unittest.skip("P3")
    def test_verificar_idempotente(self):
        """dos llamadas el mismo dia -> 1 recordatorio (I7); Brain falla -> reserva borrada, misma pre-orden; timeout"""

    @unittest.skip("P3")
    def test_em_transito(self):
        """pedido del reloj o pre-orden aceptada con entrega futura -> no alerta (I9); dedupe por pedido_id"""

    @unittest.skip("P3")
    def test_janela(self):
        """00:30 -> no alerta; 10:00 -> alerta"""

    @unittest.skip("P3")
    def test_coletor_resiliente(self):
        """excepcion en verificar -> collector_runs ok=1 se mantiene"""


if __name__ == "__main__":
    unittest.main()
