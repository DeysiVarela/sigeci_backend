from django.test import SimpleTestCase

from .views import MAX_COAUTHORS, _validate_coauthors


class ValidateCoauthorsTests(SimpleTestCase):
    def valid(self, **extra):
        item = {"coauthor_fullname": "Luis Pérez", "coauthor_email": "luis@u.edu"}
        item.update(extra)
        return item

    def test_lista_vacia_es_valida(self):
        clean, error = _validate_coauthors([])
        self.assertEqual(clean, [])
        self.assertIsNone(error)

    def test_limpia_espacios_y_collage_opcional(self):
        clean, error = _validate_coauthors([self.valid(coauthor_fullname="  Luis Pérez ")])
        self.assertIsNone(error)
        self.assertEqual(clean[0]["coauthor_fullname"], "Luis Pérez")
        self.assertIsNone(clean[0]["coauthor_collage"])
        self.assertIsNone(clean[0]["coauthor_id"])

    def test_debe_ser_lista(self):
        self.assertIsNotNone(_validate_coauthors("x")[1])
        self.assertIsNotNone(_validate_coauthors({"a": 1})[1])

    def test_campos_obligatorios_y_largos(self):
        self.assertIsNotNone(_validate_coauthors([self.valid(coauthor_fullname=" ")])[1])
        self.assertIsNotNone(_validate_coauthors([self.valid(coauthor_email="")])[1])
        self.assertIsNotNone(_validate_coauthors([self.valid(coauthor_fullname="x" * 151)])[1])
        self.assertIsNotNone(_validate_coauthors([self.valid(coauthor_collage="x" * 201)])[1])

    def test_correo_invalido(self):
        self.assertIsNotNone(_validate_coauthors([self.valid(coauthor_email="sin-arroba")])[1])

    def test_correo_repetido_ignora_mayusculas(self):
        items = [self.valid(), self.valid(coauthor_email="LUIS@u.edu")]
        self.assertIsNotNone(_validate_coauthors(items)[1])

    def test_correo_igual_al_autor_principal(self):
        self.assertIsNotNone(_validate_coauthors([self.valid()], author_email="Luis@U.edu")[1])

    def test_coauthor_id_debe_ser_entero_y_no_repetirse(self):
        self.assertIsNotNone(_validate_coauthors([self.valid(coauthor_id="3")])[1])
        items = [self.valid(coauthor_id=3), self.valid(coauthor_email="b@u.edu", coauthor_id=3)]
        self.assertIsNotNone(_validate_coauthors(items)[1])

    def test_maximo_diez_coautores(self):
        self.assertEqual(MAX_COAUTHORS, 10)
        diez = [self.valid(coauthor_email=f"c{i}@u.edu") for i in range(10)]
        once = diez + [self.valid(coauthor_email="c10@u.edu")]
        self.assertIsNone(_validate_coauthors(diez)[1])
        clean, error = _validate_coauthors(once)
        self.assertIsNone(clean)
        self.assertIn("10", error)
