"""OMML, the XML in which PowerPoint stores an equation → LaTeX that KaTeX reads.

``to_latex`` is the one entry. Names are matched by local name, so Strict OOXML reads like
the usual files. Nothing is left out in silence: an element, an accent or a delimiter that
is not known here still prints what it holds.
"""

from __future__ import annotations

import itertools
import re
import unicodedata

from .office import child, children, local_name, namespaced_attribute

# Structures nested deeper than this print their characters as one run (no RecursionError).
_MAX_DEPTH = 60

# ---- characters ----

# KaTeX's function names.
_FUNCTIONS = frozenset(
    "arccos arcsin arctan arg cos cosh cot coth csc deg det dim exp gcd hom inf ker lg lim liminf limsup "
    "ln log max min Pr sec sin sinh sup tan tanh".split()
)
# Those that take a limit below as a plain subscript.
_LIMIT_COMMANDS = frozenset(rf"\{name}" for name in "lim limsup liminf max min sup inf det gcd Pr".split())

_GREEK = {
    "α": r"\alpha", "β": r"\beta", "γ": r"\gamma", "δ": r"\delta", "ε": r"\varepsilon", "ζ": r"\zeta",
    "η": r"\eta", "θ": r"\theta", "ι": r"\iota", "κ": r"\kappa", "λ": r"\lambda", "μ": r"\mu", "ν": r"\nu",
    "ξ": r"\xi", "π": r"\pi", "ρ": r"\rho", "σ": r"\sigma", "ς": r"\varsigma", "τ": r"\tau",
    "υ": r"\upsilon", "φ": r"\varphi", "χ": r"\chi", "ψ": r"\psi", "ω": r"\omega",
    "ϵ": r"\epsilon", "ϕ": r"\phi", "ϑ": r"\vartheta", "ϱ": r"\varrho", "ϖ": r"\varpi", "ϰ": r"\varkappa",
    "Γ": r"\Gamma", "Δ": r"\Delta", "Θ": r"\Theta", "ϴ": r"\Theta", "Λ": r"\Lambda", "Ξ": r"\Xi", "Π": r"\Pi",
    "Σ": r"\Sigma", "Υ": r"\Upsilon", "Φ": r"\Phi", "Ψ": r"\Psi", "Ω": r"\Omega",
}
# Greek letters that look Latin: LaTeX has no command for them.
_LATIN_LOOKALIKES = dict(zip("ΑΒΕΖΗΙΚΜΝΟΡΤΧο", "ABEZHIKMNOPTXo", strict=True))
# Latin letters with a command of their own, read before any decomposition (ℓ would become l).
_LATIN_COMMANDS = {"ℓ": r"\ell", "ℏ": r"\hbar", "ı": r"\imath", "ȷ": r"\jmath"}

_OPERATORS = {
    "∑": r"\sum", "∏": r"\prod", "∐": r"\coprod", "∫": r"\int", "∬": r"\iint", "∭": r"\iiint",
    "∮": r"\oint", "∯": r"\oiint", "∰": r"\oiiint", "⋃": r"\bigcup", "⋂": r"\bigcap", "⋁": r"\bigvee",
    "⋀": r"\bigwedge", "⨁": r"\bigoplus", "⨂": r"\bigotimes", "⨀": r"\bigodot", "⨄": r"\biguplus",
    "⨆": r"\bigsqcup",
}
_DEGREE = r"{}^{\circ}"
_SIGNS = {
    "−": "-", "–": "-", "‐": "-", "∗": "*", "×": r"\times", "÷": r"\div", "·": r"\cdot", "⋅": r"\cdot",
    "±": r"\pm", "∓": r"\mp", "≤": r"\leq", "⩽": r"\leq", "≥": r"\geq", "⩾": r"\geq", "≠": r"\neq",
    "≈": r"\approx", "≡": r"\equiv", "∼": r"\sim", "≃": r"\simeq", "≅": r"\cong", "∝": r"\propto",
    "≪": r"\ll", "≫": r"\gg", "→": r"\to", "←": r"\leftarrow", "↔": r"\leftrightarrow",
    "⇒": r"\Rightarrow", "⇐": r"\Leftarrow", "⇔": r"\Leftrightarrow", "↦": r"\mapsto", "∞": r"\infty",
    "∂": r"\partial", "∇": r"\nabla", "∈": r"\in", "∉": r"\notin", "⊂": r"\subset", "⊆": r"\subseteq",
    "⊃": r"\supset", "⊇": r"\supseteq", "∪": r"\cup", "∩": r"\cap", "∅": r"\emptyset", "∀": r"\forall",
    "∃": r"\exists", "∧": r"\wedge", "∨": r"\vee", "¬": r"\neg", "⊥": r"\perp", "⟂": r"\perp",
    "⫫": r"\perp\!\!\!\perp", "∥": r"\parallel", "‖": r"\|", "∣": r"\mid", "…": r"\ldots", "⋯": r"\cdots",
    "⋮": r"\vdots", "⋱": r"\ddots", "√": r"\surd", "∘": r"\circ", "°": _DEGREE, "∖": r"\setminus",
    "≔": r"\coloneqq", "≜": r"\triangleq",
    "$": r"\$", "%": r"\%", "#": r"\#", "&": r"\&", "_": r"\_", "{": r"\{", "}": r"\}",
    "\\": r"\backslash", "~": r"\sim", "^": r"\text{\textasciicircum}",
    **_OPERATORS,
}
_PRIMES = {"′": 1, "'": 1, "″": 2, "‴": 3}
_TEXT_ESCAPES = {
    **{c: f"\\{c}" for c in "$%#&_{}"},
    "\\": r"\textbackslash{}", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}",
}
# Each accent over one character, and over more.
_ACCENTS = {
    "\u0302": (r"\hat", r"\widehat"), "\u0303": (r"\tilde", r"\widetilde"),
    "\u0304": (r"\bar", r"\overline"), "\u0305": (r"\bar", r"\overline"),
    "\u20d7": (r"\vec", r"\overrightarrow"),
    **{mark: (command, command) for mark, command in {
        "\u0300": r"\grave", "\u0301": r"\acute", "\u0306": r"\breve", "\u0307": r"\dot", "\u0308": r"\ddot",
        "\u030a": r"\mathring", "\u030c": r"\check", "\u0332": r"\underline", "\u20d6": r"\overleftarrow",
        "\u20e1": r"\overleftrightarrow", "\u20db": r"\overset{\ldots}",
    }.items()},
}
_NEGATION_SLASH = "\u0338"
_NOT = r"\not"
# KaTeX refuses these signs inside \text{...}, and every combining mark of the block U+0300 to U+036F
# but the ones of _TEXT_ACCENTS.
_NOT_IN_TEXT = frozenset("·≠≔∉⟂⟦⟧‼∌∷∹≕≘≙≚≛≝≞≟⌜⌝⌞⌟⦃⦄⦵⩴") | frozenset(_OPERATORS)
_TEXT_ACCENTS = frozenset("\u0300\u0301\u0302\u0303\u0304\u0306\u0307\u0308\u030a\u030b\u030c\u0327")

# ---- structures ----

_DELIMITERS = {
    **{c: c for c in "()[]|/"}, "{": r"\{", "}": r"\}", "‖": r"\|", "∥": r"\|",
    "⟨": r"\langle", "〈": r"\langle", "⟩": r"\rangle", "〉": r"\rangle",
    "⌊": r"\lfloor", "⌋": r"\rfloor", "⌈": r"\lceil", "⌉": r"\rceil",
}
_ARROWS = {
    "→": r"\xrightarrow", "←": r"\xleftarrow", "↔": r"\xleftrightarrow",
    "⇒": r"\xRightarrow", "⇐": r"\xLeftarrow", "⇔": r"\xLeftrightarrow",
}
_UNDERBRACE, _OVERBRACE = "⏟", "⏞"
# Content that makes the delimiters around it grow.
_TALL = frozenset({"f", "nary", "rad", "m", "eqArr", "limLow", "limUpp", "groupChr"})
# Structures that keep a base in braces even when they hold one character.
_NEEDS_BRACES = frozenset({"sSub", "sSup", "sSubSup", "sPre", "f", "d", "nary", "func", "limLow", "limUpp"})

_COMMAND_RE = re.compile(r"\\[A-Za-z]+")
_ENDS_IN_COMMAND_RE = re.compile(r"\\[A-Za-z]+\Z")


def to_latex(element) -> str:
    """The LaTeX of one OMML element (usually an ``m:oMath``), on one line, without ``$`` around it.

    ``""`` when the element holds no text, as an equation box that was never filled in.
    """
    if not _text(element).strip():
        return ""
    return _element(element, 0).strip()


# ---- reading the tree ----


def _children(element) -> list:
    """The children of ``element``; of an ``mc:AlternateContent``, those of its first Choice."""
    if local_name(element.tag) == "AlternateContent":
        element = child(element, "Choice")
    return [] if element is None else list(element)


def _parts(element) -> list:
    """The children of ``element`` that print: no property element, the content of an ``mc:AlternateContent``."""
    parts = []
    stack = _children(element)[::-1]
    while stack:
        el = stack.pop()
        name = local_name(el.tag)
        if name == "AlternateContent":
            stack.extend(reversed(_children(el)))
        elif not name.endswith("Pr"):
            parts.append(el)
    return parts


def _inside(element):
    """``element`` and everything in it that prints, in document order (a stack: any depth is safe)."""
    stack = [element]
    while stack:
        el = stack.pop()
        yield el
        stack.extend(reversed(_parts(el)))


def _text(element) -> str:
    """The characters of every ``m:t`` in ``element``."""
    return "".join(el.text or "" for el in _inside(element) if local_name(el.tag) == "t")


def _named(element, name: str) -> list:
    return [el for el in _parts(element) if local_name(el.tag) == name]


def _only_part(element):
    """The one child of ``element`` that prints, or ``None`` when there are none or several."""
    parts = _parts(element) if element is not None else []
    return parts[0] if len(parts) == 1 else None


def _argument(element, name: str):
    """The first argument ``name`` of a structure, or ``None``."""
    found = _named(element, name)
    return found[0] if found else None


def _value(element, prop: str, default: str = "") -> str:
    """The value of the property ``prop`` of a structure; ``default`` when it is absent or has no value."""
    found = child(child(element, f"{local_name(element.tag)}Pr"), prop)
    value = None if found is None else namespaced_attribute(found, "val")
    return default if value is None else value


def _is_on(prop) -> bool:
    """An on/off property: on when present without a value, or with 1, on or true."""
    return prop is not None and namespaced_attribute(prop, "val") in (None, "1", "on", "true")


def _hidden(element, prop: str) -> bool:
    return _is_on(child(child(element, f"{local_name(element.tag)}Pr"), prop))


# ---- printing ----


def _join(pieces) -> str:
    r"""The pieces one after another; one space between a command name and a letter or digit (``\beta x``)."""
    out: list[str] = []
    for piece in pieces:
        if not piece:
            continue
        if out and (piece[0].isalpha() or piece[0].isdecimal()) and _ENDS_IN_COMMAND_RE.search(out[-1]):
            out.append(" ")
        out.append(piece)
    return "".join(out)


def _element(element, depth: int) -> str:
    """One element: a run, a structure known here, or else its children in order."""
    if depth > _MAX_DEPTH:
        return _run(_text(element))
    name = local_name(element.tag)
    if name in ("r", "t"):
        return _runs([element])
    structure = _STRUCTURES.get(name)
    return structure(element, depth) if structure is not None else _content(element, depth)


def _content(container, depth: int, aligned: bool = False) -> str:
    """The children of an argument (or of an unknown element), neighbouring runs read together.

    ``aligned``: an ``&`` in a run is an alignment mark (the ``m:e`` of an ``eqArr``).
    """
    if container is None:
        return ""
    pieces: list[str] = []
    runs: list = []
    for el in _parts(container):
        if local_name(el.tag) in ("r", "t"):
            runs.append(el)
            continue
        pieces += [_runs(runs, aligned), _element(el, depth + 1)]
        runs = []
    return _join([*pieces, _runs(runs, aligned)])


def _runs(runs: list, aligned: bool = False) -> str:
    """Neighbouring runs; those with the same nor, sty and scr are one run."""
    merged: list[list] = []  # [properties, text]
    texts = _settled([_text(el) for el in runs], aligned)
    for el, text in zip(runs, texts, strict=True):
        properties = _run_properties(el)
        if merged and merged[-1][0] == properties:
            merged[-1][1] += text
        elif text:
            merged.append([properties, text])
    if not aligned:
        return _print_runs(merged)
    # Cut at each "&"; the white space beside one goes, in the run before or after it too.
    cells: list[list] = [[]]
    for properties, text in merged:
        for k, piece in enumerate(text.split("&")):
            if k > 0:
                cells.append([])
            if piece:
                cells[-1].append([properties, piece])
    for k, cell in enumerate(cells):
        if cell and k > 0:
            cell[0][1] = cell[0][1].lstrip()
        if cell and k < len(cells) - 1:
            cell[-1][1] = cell[-1][1].rstrip()
    return "&".join(map(_print_runs, cells))


def _settled(texts: list[str], aligned: bool = False) -> list[str]:
    """The texts of neighbouring runs without format characters, each negation slash right after its character.

    A slash belongs to the last visible character before it, over white space, combining marks, the
    alignment mark ``&`` and the end of a run. One with no such character before it goes.
    """
    settled: list[list[str]] = [[] for _ in texts]
    slashed = None  # where the last visible character stands: (its list, its index)
    for out, text in zip(settled, texts, strict=True):
        for ch in _without_format(text):
            if ch == _NEGATION_SLASH:
                if slashed is not None and not slashed[0][slashed[1]].endswith(ch):
                    slashed[0][slashed[1]] += ch
                continue
            out.append(ch)
            if not (ch.isspace() or unicodedata.category(ch) == "Mn" or (aligned and ch == "&")):
                slashed = (out, len(out) - 1)
    return ["".join(out) for out in settled]


def _print_runs(runs: list) -> str:
    """Neighbouring ``[properties, text]`` runs: text runs one by one, the runs between them together."""
    pieces: list[str] = []
    for is_text, group in itertools.groupby(_cut_text_runs(runs), key=lambda run: run[0][0]):
        if is_text:
            pieces.append(_join(_text_run(text) for _, text in group))
        else:
            after_text = bool(pieces and pieces[-1])
            pieces.append(_math_runs([(text, sty, scr) for (_, sty, scr), text in group], after_text))
    return _join(pieces)


_NO_PROPERTIES = (False, "", "")


def _cut_text_runs(runs: list) -> list:
    r"""The runs, each ``m:nor`` one cut at the characters that cannot stand in ``\text{...}``.

    Those are the signs that KaTeX refuses in there and every character with the negation slash. They
    become runs without properties, so they print as in any other run.
    """
    cut: list[tuple] = []
    for properties, text in runs:
        if not properties[0]:
            cut.append((properties, text))
            continue
        for outside, group in itertools.groupby(
            _with_marks([text]), key=lambda found: _NEGATION_SLASH in found[2] or _plain(found[1]) in _NOT_IN_TEXT
        ):
            cut.append((_NO_PROPERTIES if outside else properties, "".join(ch + marks for _, ch, marks in group)))
    return cut


def _run_properties(run) -> tuple[bool, str, str]:
    """(is text, m:sty, m:scr) of one run."""
    nor, sty, scr = False, "", ""
    for properties in children(run, "rPr"):  # an a:rPr beside the m:rPr holds none of the three
        nor = nor or _is_on(child(properties, "nor"))
        for prop in children(properties, "sty"):
            sty = namespaced_attribute(prop, "val") or ""
        for prop in children(properties, "scr"):
            scr = namespaced_attribute(prop, "val") or ""
    return nor, sty, scr


def _plain(ch: str) -> str:
    """The character a styled letter stands for (𝑋 → X, ℝ → R): its ``<font>`` decomposition, one step.

    Not NFKC, which would also turn ϵ into ε.
    """
    kind, _, code = unicodedata.decomposition(ch).partition(" ")
    return chr(int(code, 16)) if kind == "<font>" else ch


def _without_format(text: str) -> str:
    return "".join(c for c in text if unicodedata.category(c) != "Cf")


def _text_run(text: str) -> str:
    r"""The characters of an ``m:nor`` run as ``\text{...}``, none of them one that KaTeX refuses in there.

    A combining mark is kept where KaTeX reads it: right after a character that prints as itself.
    """
    words, takes_mark = "", False
    for ch in re.sub(r"\s+", " ", "".join(map(_plain, text))):
        if unicodedata.category(ch) == "Mn":
            if takes_mark and (ch in _TEXT_ACCENTS or not "\u0300" <= ch <= "\u036f"):
                words += ch
        else:
            words += _TEXT_ESCAPES.get(ch, ch)
            takes_mark = ch != " " and ch not in _TEXT_ESCAPES
    return rf"\text{{{words}}}" if words else ""


def _run(text: str) -> str:
    """Characters without run properties, as letters and signs."""
    return _print_runs([(_NO_PROPERTIES, *_settled([text]))])


def _math_runs(runs: list[tuple[str, str, str]], after_text: bool) -> str:
    r"""Neighbouring runs (text, sty, scr) of letters and signs, none of them ``m:nor``.

    White space, combining marks, primes and raised or lowered characters are read across the runs; a
    style command ends with its run. ``after_text``: a ``\text{...}`` stands right before them.
    """
    groups: list[tuple[int, str, list[str]]] = []  # (run, style command, pieces): neighbours of one style together
    after_letter = space = False
    # Whether the base before has a superscript, a subscript. KaTeX refuses a prime after a superscript, and a
    # raised or lowered character takes the place of an earlier one without an error: "{}" is a new base for it.
    # At the start a structure with scripts of its own may stand before these runs.
    raised = lowered = not after_text
    kind_before = ""
    for k, ch, marks in _with_marks([text for text, _, _ in runs]):
        if ch.isspace():
            space = True
            continue
        is_letter = _is_letter_or_digit(ch)
        if is_letter and after_letter and space:
            groups.append((k, "", [r"\ "]))
        after_letter, space = is_letter, False
        style = kind = ""
        if is_letter:
            _, sty, scr = runs[k]
            run_style = _style_words(scr.upper(), "BOLD" if sty in ("b", "bi") else "")
            style, printed = _letter(ch, run_style, upright=sty == "p")
            accents = [_ACCENTS[mark][0] for mark in marks if mark in _ACCENTS] if _is_latin_or_greek(ch) else []
            if accents or _NEGATION_SLASH in marks:
                style, printed = "", _styled(style, [printed])
                for accent in accents:
                    printed = f"{accent}{{{printed}}}"
            if _NEGATION_SLASH in marks:
                printed = _join([_NOT, printed])
        else:
            printed, kind = _sign(ch, marks)
        # Neighbours of one kind are one script: x'', x²³. A degree sign brings its own "{}".
        if kind != kind_before and (
            (kind in ("prime", "<super>") and raised) or (kind == "<sub>" and lowered)
        ):
            printed = "{}" + printed
            raised = lowered = False
        if kind == "<sub>":
            lowered = True
        elif kind in ("prime", "<super>"):
            raised = True
        else:
            raised, lowered = kind == "degree", False
        kind_before = kind
        if style and groups and groups[-1][:2] == (k, style):
            groups[-1][2].append(printed)
        else:
            groups.append((k, style, [printed]))
    return _join(_styled(style, pieces) for _, style, pieces in groups)


def _script_kind(ch: str) -> str:
    """How a sign is raised or lowered: ``prime``, ``degree``, ``<super>``, ``<sub>``, or ``""`` for neither."""
    if ch in _PRIMES:
        return "prime"
    if _SIGNS.get(ch) == _DEGREE:
        return "degree"
    tag = unicodedata.decomposition(ch).partition(" ")[0]
    return tag if tag in ("<super>", "<sub>") else ""


def _with_marks(texts: list[str]) -> list[tuple[int, str, str]]:
    """Each character as (index of its text, character, the combining marks (Mn) right after it).

    Marks at the start of a text belong to the last character before it; with none before, they go.
    """
    found: list[tuple[int, str, str]] = []
    for k, text in enumerate(texts):
        for ch in text:
            if unicodedata.category(ch) != "Mn":
                found.append((k, ch, ""))
            elif found:
                at, base, marks = found[-1]
                found[-1] = (at, base, marks + ch)
    return found


def _sign(ch: str, marks: str) -> tuple[str, str]:
    r"""(LaTeX, script kind) of a character that is no letter or digit.

    With the negation slash it is its negated sign (= is ≠), or ``\not`` before it when there is none.
    """
    ch = _plain(ch)  # 𝜕 and 𝛻 are styled signs
    slashed = _NEGATION_SLASH in marks
    if slashed:
        composed = unicodedata.normalize("NFC", ch + _NEGATION_SLASH)
        if len(composed) == 1:
            ch, slashed = composed, False
    printed = "'" * _PRIMES[ch] if ch in _PRIMES else _SIGNS.get(ch, ch)
    return _join([_NOT if slashed else "", printed]), _script_kind(ch)


def _is_letter_or_digit(ch: str) -> bool:
    category = unicodedata.category(_plain(ch))
    return category.startswith("L") or category == "Nd"


def _is_latin_or_greek(ch: str) -> bool:
    return unicodedata.name(_plain(ch), "").split(" ", 1)[0] in ("LATIN", "GREEK")


def _style_words(*words: str) -> frozenset[str]:
    return frozenset(words) & {"DOUBLE-STRUCK", "SCRIPT", "FRAKTUR", "BLACK-LETTER", "BOLD"}


_UPRIGHT = r"\mathrm"


def _letter(ch: str, run_style: frozenset[str], upright: bool) -> tuple[str, str]:
    """(style command or "", LaTeX) of one letter or digit; the character's own style comes before the run's."""
    if ch in _LATIN_COMMANDS:
        return "", _LATIN_COMMANDS[ch]
    base = _plain(ch)
    if base in _LATIN_COMMANDS:  # 𝚤 and 𝚥
        return "", _LATIN_COMMANDS[base]
    base = _LATIN_LOOKALIKES.get(base, base)
    if not base.isascii() and base not in _GREEK:
        return (r"\text", base) if base.isalpha() else ("", base)
    own_style = _style_words(*unicodedata.name(ch, "").split()) if base != ch else frozenset()
    style = _style_command(base, own_style) or _style_command(base, run_style)
    if not style and upright and base.isascii() and base.isalpha():
        style = _UPRIGHT
    return style, _GREEK.get(base, base)


def _style_command(base: str, words: frozenset[str]) -> str:
    if "DOUBLE-STRUCK" in words and (base.isupper() or base.isdigit()):
        return r"\mathbb"
    if "SCRIPT" in words and base.isupper():
        return r"\mathcal"
    if words & {"FRAKTUR", "BLACK-LETTER"} and base.isalpha():
        return r"\mathfrak"
    if "BOLD" in words:
        return r"\mathbf" if base.isascii() else r"\boldsymbol"
    return ""


def _styled(style: str, pieces: list[str]) -> str:
    body = _join(pieces)
    if style == _UPRIGHT and body in _FUNCTIONS:
        return f"\\{body}"
    return f"{style}{{{body}}}" if style else body


# ---- scripts, fractions, roots ----


def _only_primes(container) -> int:
    """How many ``\\prime`` a superscript prints that holds primes and nothing else; 0 for any other."""
    if any(local_name(el.tag) not in ("r", "t") for el in _parts(container)) or _NEGATION_SLASH in _text(container):
        return 0
    marks = [_PRIMES.get(c, 0) for c in _visible(container)]
    return sum(marks) if all(marks) else 0


def _scripts(element, depth: int) -> str:
    """``_{sub}^{sup}`` of a structure; an empty, missing or hidden script prints nothing."""
    out = ""
    for name, sign in (("sub", "_"), ("sup", "^")):
        container = _argument(element, name)
        if container is None or _hidden(element, f"{name}Hide"):
            continue
        primes = _only_primes(container) if name == "sup" else 0
        script = r"\prime" * primes or _content(container, depth)
        if script:
            out += f"{sign}{{{script}}}"
    return out


def _visible(element) -> str:
    """The characters of ``element`` that are seen by themselves: no white space, format or combining ones."""
    return "".join(c for c in _text(element) if not c.isspace() and unicodedata.category(c) not in ("Cf", "Mn"))


def _base(container, depth: int) -> str:
    """The base of a script, in braces unless a script can follow it as it stands."""
    printed = _content(container, depth)
    if not printed:
        return "{}"
    only = _only_part(container)
    if only is not None and local_name(only.tag) == "d" and _value(only, "endChr", ")"):
        return printed
    if _COMMAND_RE.fullmatch(printed):
        return printed
    # "{}" begins a lone degree sign, prime or raised or lowered character: a script already, so KaTeX refuses
    # another after it or drops the first.
    if len(_visible(container)) == 1 and not printed.startswith(("{}", _NOT + "{}")):
        if not any(local_name(el.tag) in _NEEDS_BRACES for el in _inside(container)):
            return printed
    return f"{{{printed}}}"


def _script(element, depth: int) -> str:
    base, scripts = _argument(element, "e"), _scripts(element, depth)
    return _base(base, depth) + scripts if scripts else _content(base, depth)


def _pre_script(element, depth: int) -> str:
    scripts = _scripts(element, depth)
    return _join(["{}" + scripts if scripts else "", _content(_argument(element, "e"), depth)])


def _fraction(element, depth: int) -> str:
    num, den = (_content(_argument(element, name), depth) for name in ("num", "den"))
    kind = _value(element, "type")
    if kind == "noBar":
        return rf"\genfrac{{}}{{}}{{0pt}}{{}}{{{num}}}{{{den}}}"
    if kind == "lin":
        return f"{{{num}}}/{{{den}}}"
    if kind == "skw":
        return f"{{}}^{{{num}}}/_{{{den}}}"
    return rf"\frac{{{num}}}{{{den}}}"


def _radical(element, depth: int) -> str:
    degree = "" if _hidden(element, "degHide") else _content(_argument(element, "deg"), depth)
    # KaTeX ends the index at the first "]", and drops the first "{" and the last "}" of "{ab}^{2}".
    if "]" in degree or degree.startswith("{"):
        degree = f"{{{degree}}}"
    index = f"[{degree}]" if degree else ""
    return rf"\sqrt{index}{{{_content(_argument(element, 'e'), depth)}}}"


# ---- operators, delimiters, functions ----


def _nary(element, depth: int) -> str:
    char = _value(element, "chr", "∫")
    scripts = _scripts(element, depth)
    operator = _OPERATORS.get(char)
    if operator is None:
        printed = _run(char)
        # Scripts without an operator stand on {}, not on what comes before the structure.
        operator = rf"\mathop{{{printed}}}" if printed else "{}" if scripts else ""
    return _join([operator + scripts, _content(_argument(element, "e"), depth)])


def _delimited(element, depth: int) -> str:
    opening, closing = _value(element, "begChr", "("), _value(element, "endChr", ")")
    arguments = _named(element, "e")
    if (opening, closing) == ("(", ")") and len(arguments) == 1:
        only = _only_part(arguments[0])
        if only is not None and local_name(only.tag) == "f" and _value(only, "type") == "noBar":
            num, den = (_content(_argument(only, name), depth + 1) for name in ("num", "den"))
            return rf"\binom{{{num}}}{{{den}}}"
    separator = _value(element, "sepChr", "|")
    tall = any(local_name(el.tag) in _TALL for argument in arguments for el in _inside(argument))
    # \left and \right take only KaTeX's own delimiters, "." for none.
    if tall and all(not char or char in _DELIMITERS for char in (opening, closing)):
        before = r"\left" + (_DELIMITERS[opening] if opening else ".")
        after = r"\right" + (_DELIMITERS[closing] if closing else ".")
        between = rf"\middle{_DELIMITERS[separator]}" if separator in _DELIMITERS else _run(separator)
    else:
        before, after, between = (_DELIMITERS.get(char) or _run(char) for char in (opening, closing, separator))
    pieces = [before]
    for k, argument in enumerate(arguments):
        pieces += [between if k else "", _content(argument, depth)]
    return _join([*pieces, after])


def _function(element, depth: int) -> str:
    name = _argument(element, "fName")
    printed = _content(name, depth)
    if name is not None and all(local_name(el.tag) == "r" for el in _parts(name)):
        letters = _text(name)
        if letters.isascii() and letters.isalpha():
            printed = f"\\{letters}" if letters in _FUNCTIONS else rf"\operatorname{{{letters}}}"
    return _join([printed, _content(_argument(element, "e"), depth)])


# ---- accents, braces, limits ----


def _accent(element, depth: int) -> str:
    argument = _argument(element, "e")
    printed = _content(argument, depth)
    commands = _ACCENTS.get(_value(element, "chr", "\u0302"))
    if commands is None:
        return printed
    wide = argument is not None and len(_visible(argument)) > 1
    return f"{commands[wide]}{{{printed}}}"


def _bar(element, depth: int) -> str:
    command = r"\overline" if _value(element, "pos") == "top" else r"\underline"
    return f"{command}{{{_content(_argument(element, 'e'), depth)}}}"


def _group_character(element, depth: int) -> str:
    char, on_top = _value(element, "chr", _UNDERBRACE), _value(element, "pos") == "top"
    printed = _content(_argument(element, "e"), depth)
    if char == _UNDERBRACE:
        return rf"\underbrace{{{printed}}}"
    if char == _OVERBRACE:
        return rf"\overbrace{{{printed}}}"
    if char in _ARROWS:  # the place of the arrow: a text under it when it is on top
        return f"{_ARROWS[char]}[{{{printed}}}]{{}}" if on_top else f"{_ARROWS[char]}{{{printed}}}"
    sign = _run(char)
    if not sign:
        return printed
    return rf"\{'overset' if on_top else 'underset'}{{{sign}}}{{{printed}}}"


def _limit(element, depth: int) -> str:
    """``limLow`` and ``limUpp``: a script of a brace or of an operator such as ``\\lim``, else a stack."""
    lower = local_name(element.tag) == "limLow"
    container = _argument(element, "e")
    base, limit = _content(container, depth), _content(_argument(element, "lim"), depth)
    if not limit:
        return base
    only = _only_part(container)
    brace = _UNDERBRACE if lower else _OVERBRACE
    on_brace = (
        only is not None and local_name(only.tag) == "groupChr" and _value(only, "chr", _UNDERBRACE) == brace
    )
    if on_brace or (lower and base in _LIMIT_COMMANDS):
        return f"{base}{'_' if lower else '^'}{{{limit}}}"
    return rf"\{'underset' if lower else 'overset'}{{{limit}}}{{{base}}}"


# ---- arrays, boxes ----

# With the space: KaTeX reads "\\[" as a length.
_ROW_END = r"\\ "


def _equation_array(element, depth: int) -> str:
    rows = _ROW_END.join(_content(e, depth, aligned=True) for e in _named(element, "e"))
    return rf"\begin{{aligned}}{rows}\end{{aligned}}"


def _matrix(element, depth: int) -> str:
    rows = _ROW_END.join(
        "&".join(_content(e, depth) for e in _named(row, "e")) for row in _named(element, "mr")
    )
    return rf"\begin{{matrix}}{rows}\end{{matrix}}"


def _border_box(element, depth: int) -> str:
    return rf"\boxed{{{_content(_argument(element, 'e'), depth)}}}"


def _phantom(element, depth: int) -> str:
    printed = _content(_argument(element, "e"), depth)
    return rf"\phantom{{{printed}}}" if _value(element, "show") in ("0", "off", "false") else printed


# Every other element, ``m:box`` included, prints its children in order.
_STRUCTURES = {
    "sSub": _script, "sSup": _script, "sSubSup": _script, "sPre": _pre_script,
    "f": _fraction, "rad": _radical, "nary": _nary, "d": _delimited, "func": _function,
    "acc": _accent, "bar": _bar, "groupChr": _group_character, "limLow": _limit, "limUpp": _limit,
    "eqArr": _equation_array, "m": _matrix, "borderBox": _border_box, "phant": _phantom,
}
