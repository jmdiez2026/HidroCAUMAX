import unittest
from motor import FILAS, resolver, MAPA

class TestIntegracion(unittest.TestCase):
    def test_tabla(self):
        self.assertEqual(len(FILAS),178)
        self.assertEqual(sum(len(r["p0"]) for r in FILAS),712)
    def test_vinedo(self):
        self.assertEqual(resolver("231",2.99)["p0"],[75,34,19,14])
        self.assertEqual(resolver("231",3)["p0"],[62,28,15,10])
    def test_agua(self):
        self.assertEqual(resolver("515",3)["p0"],[0,0,0,0])
    def test_desconocido(self):
        self.assertIsNone(resolver("999",3)["p0"])
    def test_humedal(self):
        self.assertIsNone(resolver("400",3)["p0"])
        self.assertEqual(resolver("400",3,contexto="turbera")["p0"],[248,99,25,16])
    def test_candidatos(self):
        for c in MAPA:
            for p in (0,3,10):
                with self.subTest(c=c,p=p):
                    r=resolver(c,p)
                    self.assertTrue(set(r["filas"]) <= {f["id"] for f in FILAS})
                    if r["p0"] is not None:
                        self.assertEqual(len(r["p0"]),4)

if __name__=="__main__":
    unittest.main()
