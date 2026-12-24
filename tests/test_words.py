"""The words that the tool adds, one file for each language, and where they are printed."""
import json
import re
from importlib import resources

import pytest

from tutor_any_lecture import handout_checks, words

LANGUAGES = ("de", "en", "es", "fr", "it", "pt", "zh")
GROUPS = ["handout", "legend", "sheet", "progress"]
NBSP = "\u00a0"

# The words as they were agreed; "~" stands for a no-break space. English and Chinese are as they were always printed.
HANDOUT = """
key          | en         | zh        | es            | fr            | de           | pt            | it
definition   | Definition | 定义      | Definición    | Définition    | Definition   | Definição     | Definizione
theorem      | Theorem    | 定理      | Teorema       | Théorème      | Satz         | Teorema       | Teorema
method       | Method     | 方法      | Método        | Méthode       | Methode      | Método        | Metodo
example      | Example    | 例题      | Ejemplo       | Exemple       | Beispiel     | Exemplo       | Esempio
pitfall      | Pitfall    | 易错      | Error común   | Piège         | Stolperfalle | Erro comum    | Errore comune
question     | Question   | 问题      | Pregunta      | Question      | Frage        | Pergunta      | Domanda
of           | of {}      | （{}）    | ({})          | ({})          | zu {}        | ({})          | ({})
algorithm    | Algorithm  | 算法      | Algoritmo     | Algorithme    | Algorithmus  | Algoritmo     | Algoritmo
proof        | Proof      | 证明      | Demostración  | Démonstration | Beweis       | Demonstração  | Dimostrazione
solution     | Solution   | 解        | Solución      | Solution      | Lösung       | Solução       | Soluzione
key          | Key        | 要点      | Clave         | À retenir     | Merke        | Ideia-chave   | Idea chiave
exam         | Exam       | 考点      | Examen        | Examen        | Prüfung      | Exame         | Esame
note         | Note       | 注意      | Nota          | Remarque      | Hinweis      | Nota          | Nota
page         | p.~{}      | 第 {} 页  | pág.~{}       | p.~{}         | S.~{}        | p.~{}         | p.~{}
slides       | slides     | 课件      | diapositivas  | diapos        | Folien       | slides        | slide
slide        | slide      | 课件      | diapositiva   | diapo         | Folie        | slide         | slide
"""
LEGEND = """
key          | en                | zh         | es                  | fr                   | de                 | pt                   | it
definition   | definition        | 定义       | definición          | définition           | Definition         | definição            | definizione
theorem      | theorem or result | 定理或结论 | teorema o resultado | théorème ou résultat | Satz oder Ergebnis | teorema ou resultado | teorema o risultato
method       | method            | 方法       | método              | méthode              | Methode            | método               | metodo
example      | example           | 例子       | ejemplo             | exemple              | Beispiel           | exemplo              | esempio
pitfall      | pitfall           | 易错点     | error común         | piège                | Stolperfalle       | erro comum           | errore comune
question     | question          | 问题       | pregunta            | question             | Frage              | pergunta             | domanda
key          | key idea          | 重点       | idea clave          | idée clé             | Kernidee           | ideia-chave          | idea chiave
"""


def table(text: str) -> dict[str, dict[str, str]]:
    """The columns of a table above, each language with its words by key."""
    head, *rows = [[cell.strip() for cell in line.split("|")] for line in text.strip().splitlines()]
    return {tag: {row[0]: row[n].replace("~", NBSP) for row in rows} for n, tag in enumerate(head) if n}


def file_of(tag: str) -> dict[str, dict[str, str]]:
    path = resources.files("tutor_any_lecture").joinpath("data", "words", f"{tag}.json")
    return json.loads(path.read_text(encoding="utf-8"))


# ---- the files ----


def test_there_is_a_file_for_each_language():
    assert words.languages() == LANGUAGES


@pytest.mark.parametrize("tag", LANGUAGES)
def test_every_file_is_built_like_the_english_one(tag):
    english, own = file_of("en"), file_of(tag)
    assert list(english) == GROUPS
    assert {group: list(strings) for group, strings in own.items()} == {
        group: list(strings) for group, strings in english.items()}
    assert list(own) == GROUPS
    for group, strings in own.items():
        for key, text in strings.items():
            model = english[group][key]
            assert text.strip(), (group, key)
            assert sorted(re.findall(r"\{[^{}]*\}", text)) == sorted(re.findall(r"\{[^{}]*\}", model)), (group, key)
            if tag != "fr" or text.strip()[0] not in ":;":  # French has a blank before a colon and a semicolon
                assert text[0].strip() or not model[0].strip(), (group, key)
            assert text[-1].strip() or not model[-1].strip(), (group, key)


@pytest.mark.parametrize("tag", LANGUAGES)
def test_the_words_are_those_agreed_on(tag):
    own = file_of(tag)
    colon = {"zh": "：", "fr": f"{NBSP}: "}.get(tag, ": ")
    assert own["handout"] == {**table(HANDOUT)[tag], "source comma": "，" if tag == "zh" else ", ", "colon": colon}
    assert own["legend"] == table(LEGEND)[tag]
    assert own["sheet"] == {"answers": {"en": "Answers", "zh": "答案", "es": "Respuestas", "fr": "Réponses",
                                        "de": "Lösungen", "pt": "Respostas", "it": "Risposte"}[tag]}


@pytest.mark.parametrize("tag", LANGUAGES)
def test_the_fonts_hold_the_words_of_a_handout(tag):
    fonts = handout_checks._font_sets()
    held = fonts["latin"] | fonts["zh"] if tag == "zh" else fonts["latin"]
    printed = "".join(file_of(tag)["handout"].values())
    assert {c for c in printed if ord(c) not in held and not c.isspace()} == set()


def test_no_chinese_word_is_english():
    for group, strings in file_of("zh").items():
        for key, text in strings.items():
            assert not re.search(r"[A-Za-z]", re.sub(r"\{[^{}]*\}", "", text)), (group, key)


# ---- the module ----


@pytest.mark.parametrize("tag, key", [
    ("es", "es"), ("es-MX", "es"), ("zh-Hant", "zh"), ("ZH_cn", "zh"), (" pt-BR ", "pt"), ("en", "en"),
    ("zho", "zh"), ("ger", "de"), ("fra-CA", "fr"),
    ("sv", None), ("est", None), ("", None), ("../en", None),
])
def test_a_tag_is_cut_to_its_language(tag, key):
    assert words.language(tag) == key
    assert words.words("handout", tag) == file_of(key or "en")["handout"]
    assert words.words("sheet", tag) == file_of(key or "en")["sheet"]
