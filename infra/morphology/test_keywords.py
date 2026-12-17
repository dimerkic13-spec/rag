import unittest

from handler import JiebaKeywordTableHandler, lemma


class KeywordTests(unittest.TestCase):
    def setUp(self):
        self.handler = JiebaKeywordTableHandler(mode="C")

    def keys(self, text):
        return self.handler.extract_keywords(text, None)

    def test_inflections_and_verbs(self):
        for left, right in [("портами", "порта"), ("ошибок", "ошибка"), ("работает", "работали")]:
            self.assertTrue(self.keys(left) & self.keys(right))

    def test_error_codes_are_atomic(self):
        self.assertEqual(self.keys("TEST-101"), {"test-101"})
        self.assertFalse(self.keys("TEST-101") & self.keys("TEST-202"))

    def test_technical(self):
        for token in ["setup-test.exe", "IPv4", "IPv6", "TLS 1.3", "СКЗИ", "СЗИ", "ГОСТ",
                      "КриптоПро", "GigaChat", "Windows", r"C:\Temp\setup-test.exe",
                      "/opt/bin/setup", "10.0.0.1", "2001:db8::1", "::1", "18443", "1.2.3"]:
            with self.subTest(token=token):
                self.assertEqual(self.keys(token), {token.lower()})
        self.assertEqual(self.keys('“C:\\Program Files\\setup.exe”'), {r"c:\program files\setup.exe"})

    def test_dictionary_and_negation(self):
        h = JiebaKeywordTableHandler(mode="C", protected=["Моя система"])
        self.assertEqual(h.extract_keywords("моя система"), {"моя система"})
        self.assertEqual(self.keys("НЕ ни без"), {"не", "ни", "без"})
        self.assertEqual(self.keys("учёт"), self.keys("учет"))

    def test_limits_order_and_duplicates(self):
        self.assertEqual(self.keys(""), set())
        self.assertEqual(self.keys("порт порт"), self.keys("порт"))
        for n in range(5):
            f = self.handler.extract_keywords
            self.assertEqual(f("ошибки портами TEST-101", n), f("TEST-101 портами ошибки", n))
            self.assertLessEqual(len(f("ошибки портами TEST-101", n)), n)
        self.assertEqual(self.handler.extract_keywords("ошибки TEST-101", 1), {"test-101"})

    def test_cache(self):
        lemma.cache_clear()
        self.keys("портами портами")
        self.keys("портами")
        self.assertEqual(lemma.cache_info().misses, 1)
        self.assertGreater(lemma.cache_info().hits, 0)
        self.assertEqual(lemma.cache_info().maxsize, 16384)

    def test_known_morphology_limits(self):
        from nltk.stem.snowball import RussianStemmer
        import pymorphy3
        self.assertNotEqual(RussianStemmer().stem("ошибок"), RussianStemmer().stem("ошибка"))
        self.assertNotEqual(pymorphy3.MorphAnalyzer().parse("скзи")[0].normal_form, "скзи")
        self.assertEqual(self.keys("скзи"), {"скзи"})
        self.assertFalse(self.keys("установка") & self.keys("установить"))

    def test_strategies_and_original_forms(self):
        for mode in ("B", "C"):
            h = JiebaKeywordTableHandler(mode=mode)
            self.assertIn("портами", h.extract_keywords("портами"))
            self.assertEqual(h.extract_keywords("КриптоПро"), {"криптопро"})
        frequent = JiebaKeywordTableHandler(strategy="frequency")
        self.assertEqual(frequent.extract_keywords("порт порт TEST-101", 1), {"порт"})
        self.assertNotIn("портами", JiebaKeywordTableHandler(mode="lemmas").extract_keywords("портами"))

    def test_default_contract(self):
        h = JiebaKeywordTableHandler()
        words = " ".join(str(i) for i in range(25))
        self.assertIsInstance(h.extract_keywords(words), set)
        self.assertEqual(len(h.extract_keywords(words)), 10)
        self.assertEqual(len(h.extract_keywords(words, None)), 25)
        self.assertEqual(h.extract_keywords(words, 0), set())

    def test_derivation_is_opt_in(self):
        h = JiebaKeywordTableHandler(mode="C", aliases="установить=установка")
        self.assertIn("установка", h.extract_keywords("установить"))
        self.assertEqual(h.extract_keywords("TEST-202"), {"test-202"})

    def test_upstream_escaped_quotes(self):
        path = r'C:\Program Files\setup.exe'
        quoted = '"' + path + '"'
        escaped = quoted.replace('"', chr(92) + '"')
        self.assertEqual(self.keys(escaped), self.keys(quoted))
        self.assertEqual(self.keys(escaped), {path.lower()})
