"""Regression coverage for the constrained offline profile validator."""
from pathlib import Path
import tempfile
import unittest

from scripts.check_profile import BRAND_CSS, MAX_SVG_BYTES, validate_readme


class HardeningTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / "assets").mkdir()

    def check(self, body, *, orphans=False):
        return validate_readme("# Perfil\n" + body, self.root, check_orphans=orphans)

    def svg(self, body, name="sample.svg"):
        (self.root / "assets" / name).write_text(
            '<svg xmlns="http://www.w3.org/2000/svg">' + body + "</svg>", encoding="utf-8"
        )

    def test_named_anchor(self):
        self.assertEqual(self.check('<a href="#contacto">Contacto</a><a name="contacto"></a>'), [])

    def test_invalid_anchor(self):
        self.assertTrue(any("Ancla interna" in x for x in self.check('[Contacto](#missing)')))

    def test_duplicate_anchor(self):
        self.assertTrue(any("duplicada" in x for x in self.check('<a name="a"></a><a name="a"></a>')))

    def test_markdown_heading(self):
        self.assertEqual(self.check('## Mi sección\n[Ir](#mi-sección)'), [])

    def test_empty_accessible_name(self):
        self.assertTrue(any("texto accesible" in x for x in self.check('<a href="https://example.org"><strong> </strong></a>')))

    def test_image_accessible_name(self):
        self.svg("")
        self.assertEqual(self.check('<a href="https://example.org"><img src="assets/sample.svg" alt="Ejemplo"></a>'), [])

    def test_invalid_urls(self):
        for url in ("https://[bad", "https://example.org:65536", "https:///missing", "https://user@example.org", "assets/%00.svg"):
            with self.subTest(url=url):
                self.assertTrue(any("URL inválida" in x for x in self.check(f'<a href="{url}">Link</a>')))

    def test_orphan(self):
        self.svg("")
        self.assertTrue(any("huérfano" in x for x in self.check("", orphans=True)))
        self.assertEqual(self.check('![Ejemplo](assets/sample.svg)', orphans=True), [])

    def test_picture_source_counts_as_reference(self):
        self.svg("")
        self.assertEqual(self.check('<picture><source srcset="assets/sample.svg"><img src="assets/sample.svg" alt="Imagen"></picture>', orphans=True), [])

    def test_svg_css_contract(self):
        self.svg("<style>" + BRAND_CSS + "</style>", "name-gradient.svg")
        self.assertEqual(self.check(""), [])
        self.svg("<style>" + BRAND_CSS.replace("1;", "infinite;") + "</style>", "name-gradient.svg")
        self.assertTrue(any("CSS no autorizado" in x for x in self.check("")))

    def test_css_media_presence_not_sufficient(self):
        self.svg("<style>@keyframes x {} @media (prefers-reduced-motion: reduce) {}</style>", "name-gradient.svg")
        self.assertTrue(any("CSS no autorizado" in x for x in self.check("")))

    def test_namespaced_active(self):
        self.svg('<s:script xmlns:s="http://www.w3.org/2000/svg"/>')
        self.assertTrue(any("activo/animado" in x for x in self.check("")))

    def test_entity_decoded_remote(self):
        self.svg('<rect fill="url(&#104;ttps://example.org/x)"/>')
        self.assertTrue(any("recursos remotos" in x for x in self.check("")))

    def test_dtd(self):
        (self.root / "assets" / "sample.svg").write_text('<!DOCTYPE svg [<!ENTITY x "a">]><svg/>')
        self.assertTrue(any("declaración no permitida" in x for x in self.check("")))

    def test_svg_budget(self):
        self.svg(" " * MAX_SVG_BYTES)
        self.assertTrue(any("límite de tamaño" in x for x in self.check("")))

    def test_svg_depth(self):
        self.svg("<g>" * 40 + "</g>" * 40)
        self.assertTrue(any("complejidad" in x for x in self.check("")))
