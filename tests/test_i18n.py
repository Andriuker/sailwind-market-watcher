from sailwind_watcher.i18n import TRANSLATIONS, Translator


def test_en_and_es_have_identical_keys():
  assert set(TRANSLATIONS["en"].keys()) == set(TRANSLATIONS["es"].keys())


def test_translator_switching_and_formatting():
  tr = Translator("en")
  assert tr.t("scan_button") == "Scan For Markets"
  assert tr.t("markets_found", count=32) == "Found 32 markets."
  tr.set_language("es")
  assert tr.t("scan_button") == "Escanear mercados"
  assert tr.t("markets_found", count=32) == "Se encontraron 32 mercados."
  tr.set_language("fr")
  assert tr.language == "es"
  assert tr.t("unknown_key") == "unknown_key"
