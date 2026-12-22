"""omml.to_latex: one OMML element, the XML in which PowerPoint stores an equation, to one LaTeX string."""

import ast
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

import pytest

from tutor_any_lecture import omml
from tutor_any_lecture.omml import to_latex

MATH = "http://schemas.openxmlformats.org/officeDocument/2006/math"
STRICT_MATH = "http://purl.oclc.org/ooxml/officeDocument/math"
COMPATIBILITY = "http://schemas.openxmlformats.org/markup-compatibility/2006"
CTRL = "<m:ctrlPr/>"


# ---- local helpers: OMML written as XML text; a bare str is a run without m:rPr ----


def r(text, *props):
    """One m:r; each prop is (name, value), or (name, None) for a property without a value."""
    inner = "".join(f"<m:{k}/>" if v is None else f"<m:{k} m:val={quoteattr(v)}/>" for k, v in props)
    return "<m:r>" + (f"<m:rPr>{inner}</m:rPr>" if props else "") + f"<m:t>{escape(text)}</m:t></m:r>"


def nor(text):
    return r(text, ("nor", None))


def p(text):
    return r(text, ("sty", "p"))


def b(text):
    return r(text, ("sty", "b"))


def xml(*parts):
    """The parts one after another; a part that is not XML yet becomes a run."""
    return "".join(part if part.startswith("<") else r(part) if part else "" for part in parts)


def struct(name, props=None, /, **args):
    """``m:name``: its property element from ``props``, then each argument (a list: several of one name)."""
    inner = "".join(f"<m:{k} m:val={quoteattr(v)}/>" for k, v in (props or {}).items())
    body = f"<m:{name}Pr>{inner}</m:{name}Pr>" if inner else ""
    for key, value in args.items():
        for one in value if isinstance(value, list) else [value]:
            body += f"<m:{key}>{xml(one)}</m:{key}>"
    return f"<m:{name}>{body}</m:{name}>"


def matrix(*rows):
    return "<m:m>" + "".join("<m:mr>" + "".join(f"<m:e>{xml(c)}</m:e>" for c in row) + "</m:mr>" for row in rows) + "</m:m>"


def omath(*parts, math=MATH):
    return ET.fromstring(f'<m:oMath xmlns:m="{math}" xmlns:mc="{COMPATIBILITY}">{xml(*parts)}</m:oMath>')


def latex(*parts):
    return to_latex(omath(*parts))


FRACTION = struct("f", num="𝑎", den="𝑏")


# ---- O1: one pure function ----


def test_omml_uses_only_the_standard_library():
    tree = ast.parse(Path(omml.__file__).read_text(encoding="utf-8"))
    names, relative = [], []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            (names if node.level == 0 else relative).append(node.module)
    assert names
    assert all(name.split(".")[0] in sys.stdlib_module_names for name in names), names
    assert relative == ["office"]


@pytest.mark.parametrize("parts, expected", [
    (["𝑦=𝑋𝛽+𝑢"], r"y=X\beta+u"),
    (["𝛽𝑥≤5"], r"\beta x\leq 5"),
    ([p("Va"), p("r")], r"\mathrm{Var}"),
    ([" "], ""),
    ([nor(" ")], ""),
    ([struct("sSub", e="", sub=" ")], ""),
    (["𝛽", nor("x")], r"\beta\text{x}"),
    (["𝛽", p("5")], r"\beta 5"),
    ([r("x", ("nor", "0"))], "x"),
    ([r("x", ("nor", "on"))], r"\text{x}"),
    (["<mc:AlternateContent><mc:Choice>" + r("𝑎") + "</mc:Choice><mc:Choice>" + r("𝑏")
      + "</mc:Choice><mc:Fallback>" + r("𝑐") + "</mc:Fallback></mc:AlternateContent>", "𝑑"], "ad"),
    # White space between two letters, in a run of its own or at the edge of one.
    ([p("Real"), " ", p("GDP")], r"\mathrm{Real}\ \mathrm{GDP}"),
    ([p("Real GDP")], r"\mathrm{Real}\ \mathrm{GDP}"),
    ([p("Real "), "x"], r"\mathrm{Real}\ x"),
    ([p("Real"), " x"], r"\mathrm{Real}\ x"),
    ([p("Real "), " ", " x"], r"\mathrm{Real}\ x"),
    ([p("Real"), " ", "="], r"\mathrm{Real}="),
    (["=", p(" "), "x"], "=x"),
    (["a", " ", "b"], r"a\ b"),
    ([" ", p("a"), " "], r"\mathrm{a}"),
    ([p("Real "), FRACTION, " ", p("GDP")], r"\mathrm{Real}\frac{a}{b}\mathrm{GDP}"),
    ([p("Real "), nor("x"), " ", p("GDP")], r"\mathrm{Real}\text{x}\mathrm{GDP}"),
    ([struct("eqArr", e=p("Real") + r(" ") + p("GDP &") + r(" 𝑥"))],
     r"\begin{aligned}\mathrm{Real}\ \mathrm{GDP}&x\end{aligned}"),
    # The negation slash at the start of a run belongs to the sign before it.
    (["=", p("\u0338")], r"\neq"),
    (["𝑥∈", p("\u0338") + r("𝐴")], r"x\notin A"),
    ([p("\u0338"), "="], "="),
    # Across white space, across runs, and between text and other runs; it never vanishes.
    (["= ", p("\u0338")], r"\neq"),
    (["=", " ", p(" \u0338"), "𝑥"], r"\neq x"),
    ([nor("="), p("\u0338")], r"\neq"),
    (["=", nor("\u0338y")], r"\neq\text{y}"),
    ([nor("x=\u0338y")], r"\text{x}\neq\text{y}"),
    ([nor("x= \u0338y")], r"\text{x}\neq\text{ y}"),
    ([nor("x"), nor("\u0338")], r"\not x"),
    ([nor("\u0338x")], r"\text{x}"),
    ([struct("eqArr", e=r("𝑎=&") + p("\u0338") + r("𝑏"))], r"\begin{aligned}a\neq&b\end{aligned}"),
    # With no composed sign, \not stands before what the character prints.
    (["p\u0338"], r"\not p"),
    (["≪\u0338"], r"\not\ll"),
    ([b("p\u0338"), "𝑞"], r"\not\mathbf{p}q"),
    ([p("ab\u0338c")], r"\mathrm{a}\not\mathrm{b}\mathrm{c}"),
    ([p("a p\u0338")], r"\mathrm{a}\ \not\mathrm{p}"),
    (["𝑝\u0302\u0338"], r"\not\hat{p}"),
    ([nor("m≪\u0338n")], r"\text{m}\not\ll\text{n}"),
    ([struct("sSup", e="𝑥", sup="′\u0338")], r"x^{{}\not'}"),
    ([struct("sSup", e="°\u0338", sup="2")], r"{\not{}^{\circ}}^{2}"),
    (["=", FRACTION, p("\u0338")], r"=\frac{a}{b}"),
    # KaTeX refuses a prime right after a superscript.
    (["𝑥²′"], "x²{}'"),
    (["𝑥²", p("′")], "x²{}'"),
    (["𝑥²₁′"], "x²₁{}'"),
    (["𝑥′₁′"], "x'₁{}'"),
    (["𝑥₁′′+𝑦²𝑧′"], "x₁''+y²z'"),
    # A superscript character after another superscript would take its place in KaTeX, without an error.
    (["𝑓′²"], "f'{}²"),
    (["𝑓′₁²"], "f'₁{}²"),
    (["𝑓′", p("²")], "f'{}²"),
    (["5°²"], r"5{}^{\circ}{}²"),
    (["𝑥²₁³"], "x²₁{}³"),
    (["𝑓′²′"], "f'{}²{}'"),
    (["𝑥²³+𝑦′𝑧²"], "x²³+y'z²"),
    ([nor("m"), "²"], r"\text{m}²"),
    # So would a subscript character after another subscript. One that begins the runs may follow a structure.
    (["𝑥₁²₃"], "x₁²{}₃"),
    (["𝑥₁", p("²"), "₃"], "x₁²{}₃"),
    (["𝑥₁²₃⁴"], "x₁²{}₃⁴"),
    (["𝑓′₁²₃"], "f'₁{}²₃"),
    (["𝑥₁₂²³+𝑦₃"], "x₁₂²³+y₃"),
    ([struct("sSup", e="𝑥", sup="2"), "²"], "x^{2}{}²"),
    ([struct("sSub", e="𝑥", sub="1"), "₂"], "x_{1}{}₂"),
    ([struct("sSup", e="𝑥", sup="2"), "²³"], "x^{2}{}²³"),
    ([FRACTION, "₁²"], r"\frac{a}{b}{}₁²"),
    ([struct("sSup", e="²", sup="𝑛")], "{{}²}^{n}"),
    # Signs and combining marks that KaTeX refuses inside \text.
    ([nor("m·s")], r"\text{m}\cdot\text{s}"),
    ([nor("·s")], r"\cdot\text{s}"),
    ([nor("x∉A")], r"\text{x}\notin\text{A}"),
    ([nor("x≠0")], r"\text{x}\neq\text{0}"),
    ([nor("a ≔ b")], r"\text{a }\coloneqq\text{ b}"),
    ([nor("⟦a⟂b⟧")], r"⟦\text{a}\perp\text{b}⟧"),
    ([nor("total ∑"), "𝑥"], r"\text{total }\sum x"),
    ([nor("x≟y")], r"\text{x}≟\text{y}"),
    ([nor("a⦃b⦄‼")], r"\text{a}⦃\text{b}⦄‼"),
    ([nor("\u0302x\u0302\u0360 \u0302y%\u0302")], "\\text{x\u0302 y\\%}"),
    ([nor("x\u0332·\u0302"), "𝑦"], r"\text{x}\cdot y"),
])
def test_runs(parts, expected):
    assert latex(*parts) == expected


def test_strict_ooxml_reads_the_same():
    parts = [struct("nary", {"chr": "∑"}, sub="𝑖", sup="𝑛", e="𝑥"), nor(" ok")]
    assert to_latex(omath(*parts, math=STRICT_MATH)) == latex(*parts) == r"\sum_{i}^{n}x\text{ ok}"


# ---- O2: what a run prints ----


@pytest.mark.parametrize("parts, expected", [
    (["𝐗𝐘𝜷𝟏"], r"\mathbf{XY}\boldsymbol{\beta}\mathbf{1}"),
    (["𝑋∈ℝ,𝒩,ℒ,𝔼[𝑋],ℓ,ℎ"], r"X\in\mathbb{R},\mathcal{N},\mathcal{L},\mathbb{E}[X],\ell,h"),
    (["𝜖𝜀𝜙𝜑"], r"\epsilon\varepsilon\phi\varphi"),
    ([p("Var"), "(𝑋)"], r"\mathrm{Var}(X)"),
    ([p("log"), "𝑥"], r"\log x"),
    ([b("X"), b("β")], r"\mathbf{X}\boldsymbol{\beta}"),
    ([r("R", ("scr", "double-struck"))], r"\mathbb{R}"),
    ([r("R", ("scr", "double-struck"), ("sty", "p"))], r"\mathbb{R}"),
    ([p("ℝ")], r"\mathbb{R}"),
    ([r("Lg", ("scr", "script"))], r"\mathcal{L}g"),
    ([r("Lg", ("scr", "fraktur"))], r"\mathfrak{Lg}"),
    ([r("xβ1", ("sty", "bi"))], r"\mathbf{x}\boldsymbol{\beta}\mathbf{1}"),
    ([p("log2β")], r"\log 2\beta"),
    (["ℏ𝚤ȷ𝔤ℜ"], r"\hbar\imath\jmath\mathfrak{gR}"),
    (["ϑϱϖϰςοΑΧΓ𝚨"], r"\vartheta\varrho\varpi\varkappa\varsigma oAX\Gamma\mathbf{A}"),
])
def test_run_letters(parts, expected):
    assert latex(*parts) == expected


@pytest.mark.parametrize("parts, expected", [
    (["GDP per capita = 𝑌"], r"GDP\ per\ capita=Y"),
    (["𝑎 = 𝑏, 𝑐"], "a=b,c"),
    (["收入=𝑦"], r"\text{收入}=y"),
    (["𝑥é收 1"], r"x\text{é收}\ 1"),
    ([nor("if "), "𝑥>0", nor(" (5% of $3)")], r"\text{if }x>0\text{ (5\% of \$3)}"),
    ([nor("a\n\t b\\~^#&_{}\u2061𝑥")], r"\text{a b\textbackslash{}\textasciitilde{}\textasciicircum{}\#\&\_\{\}x}"),
])
def test_run_words(parts, expected):
    assert latex(*parts) == expected


@pytest.mark.parametrize("parts, expected", [
    (["𝑎−𝑏×𝑐≤𝑑≠𝑒→∞"], r"a-b\times c\leq d\neq e\to\infty"),
    (["$5% #1 a&b_c{d}\\~^"], r"\$5\%\#1\ a\&b\_c\{d\}\backslash\sim\text{\textasciicircum}"),
    (["𝑋′𝑋"], "X'X"),
    (["𝑓\u2061(𝑥)"], "f(x)"),
    (["x\u0302y\u0304+z\u0338"], r"\hat{x}\bar{y}+\not z"),
    (["𝑎=\u0338𝑏"], r"a\neq b"),
    (["𝑥∈\u0338𝐴"], r"x\notin A"),
    (["𝐱\u0302𝛽\u0303"], r"\hat{\mathbf{x}}\tilde{\beta}"),
    ([p("x\u0302y")], r"\hat{\mathrm{x}}\mathrm{y}"),
    (["𝑥\u0304\u0302"], r"\hat{\bar{x}}"),
    (["𝑥″+𝑦‴+𝑧'"], "x''+y'''+z'"),
    (["𝜕𝑦=𝛻𝑓"], r"\partial y=\nabla f"),
    (["收\u0302𝑥\u0360 \u0302𝑦"], r"\text{收}x\ y"),
    (["5°′"], r"5{}^{\circ}{}'"),
    (["𝑋⫫𝑌‖𝑍"], r"X\perp\!\!\!\perp Y\|Z"),
    (["∑𝑥⋃𝑦"], r"\sum x\bigcup y"),
])
def test_run_signs(parts, expected):
    assert latex(*parts) == expected


# ---- O3: scripts, fractions, roots ----


@pytest.mark.parametrize("parts, expected", [
    ([struct("sSub", e="𝑋", sub="1")], "X_{1}"),
    ([struct("sSub", e=struct("acc", {"chr": "\u0302"}, e="𝛽"), sub="1")], r"\hat{\beta}_{1}"),
    ([struct("sSubSup", e="𝑅", sub="𝑗", sup="2")], "R_{j}^{2}"),
    ([struct("sSup", e=struct("sSub", e="𝑥", sub="𝑖"), sup="2")], "{x_{i}}^{2}"),
    ([struct("sSup", e="ab", sup="2")], "{ab}^{2}"),
    ([struct("sSup", e=struct("d", e="𝑋′𝑋"), sup="−1")], "(X'X)^{-1}"),
    ([struct("sSup", e=struct("d", e="𝑋′𝑋") + CTRL, sup="−1")], "(X'X)^{-1}"),
    ([struct("sSup", e=struct("d", {"endChr": ""}, e="𝑋′𝑋"), sup="2")], "{(X'X}^{2}"),
    ([struct("sSup", e="𝐗", sup="′"), "𝐗"], r"\mathbf{X}^{\prime}\mathbf{X}"),
    ([struct("sSup", e="𝑥", sup="″")], r"x^{\prime\prime}"),
    ([struct("sSup", e="𝑥", sup="2"), "′"], "x^{2}{}'"),
    ([struct("sSub", e="", sub="𝑖")], "{}_{i}"),
    ([struct("sSub", sub="𝑖")], "{}_{i}"),
    ([struct("sSub", e="𝑋", sub="")], "X"),
    ([struct("sSub", e=p("log"), sub="2"), "𝑥"], r"\log_{2}x"),
    ([struct("sSup", e=struct("f", num="𝑎", den=""), sup="2")], r"{\frac{a}{}}^{2}"),
    ([struct("sSup", e="°", sup="2")], r"{{}^{\circ}}^{2}"),
    ([struct("sSubSup", e="′", sub="𝑖", sup="2")], "{{}'}_{i}^{2}"),
    ([struct("sPre", sub="1", sup="2", e="𝐻")], "{}_{1}^{2}H"),
])
def test_scripts(parts, expected):
    assert latex(*parts) == expected


@pytest.mark.parametrize("parts, expected", [
    ([FRACTION], r"\frac{a}{b}"),
    ([struct("f", {"type": "bar"}, num="𝑎", den="𝑏")], r"\frac{a}{b}"),
    ([struct("f", {"type": "noBar"}, num="𝑎", den="𝑏")], r"\genfrac{}{}{0pt}{}{a}{b}"),
    ([struct("f", {"type": "lin"}, num="𝑎", den="𝑏")], "{a}/{b}"),
    ([struct("f", {"type": "skw"}, num="𝑎", den="𝑏")], "{}^{a}/_{b}"),
    ([struct("rad", {"degHide": "1"}, deg="", e="𝑥")], r"\sqrt{x}"),
    ([struct("rad", deg="", e="𝑥")], r"\sqrt{x}"),
    ([struct("rad", deg="3", e="𝑥")], r"\sqrt[3]{x}"),
    ([struct("rad", deg=struct("sSup", e="𝑎𝑏", sup="2"), e="𝑥")], r"\sqrt[{{ab}^{2}}]{x}"),
    ([struct("rad", deg="[𝑛]", e="𝑥")], r"\sqrt[{[n]}]{x}"),
])
def test_fractions_and_roots(parts, expected):
    assert latex(*parts) == expected


# ---- O4: operators, delimiters, functions ----


@pytest.mark.parametrize("parts, expected", [
    ([struct("nary", {"chr": "∑"}, sub="𝑖=1", sup="𝑛", e=struct("sSub", e="𝑥", sub="𝑖"))], r"\sum_{i=1}^{n}x_{i}"),
    ([struct("nary", sub="0", sup="1", e="𝑓")], r"\int_{0}^{1}f"),
    ([struct("nary", {"chr": "∑", "subHide": "1", "supHide": "on"}, sub="𝑖", sup="𝑛", e="𝑥")], r"\sum x"),
    ([struct("nary", {"chr": "⨍"}, sub="𝐴", sup="", e="𝑓")], r"\mathop{⨍}_{A}f"),
    ([struct("nary", {"chr": ""}, sub="", sup="", e="𝑓")], "f"),
    (["𝑎", struct("nary", {"chr": ""}, sub="𝑖", sup="", e="𝑓")], "a{}_{i}f"),
])
def test_nary(parts, expected):
    assert latex(*parts) == expected


@pytest.mark.parametrize("parts, expected", [
    ([struct("d", e=["𝐴", "𝐵"])], "(A|B)"),
    ([struct("d", e=FRACTION)], r"\left(\frac{a}{b}\right)"),
    ([struct("d", {"begChr": "[", "endChr": "]"}, e=[FRACTION, "𝑐"])], r"\left[\frac{a}{b}\middle|c\right]"),
    ([struct("d", {"begChr": "{", "endChr": "}"}, e="𝑥")], r"\{x\}"),
    ([struct("d", {"begChr": "⌊", "endChr": "⌋"}, e="𝑥")], r"\lfloor x\rfloor"),
    ([struct("d", {"begChr": "", "endChr": "|"}, e=FRACTION)], r"\left.\frac{a}{b}\right|"),
    ([struct("d", {"begChr": "⟦", "endChr": "⟧"}, e=FRACTION)], r"⟦\frac{a}{b}⟧"),
    ([struct("d", {"begChr": "⟨", "endChr": "〉", "sepChr": ","}, e=[FRACTION, "𝑐"])],
     r"\left\langle\frac{a}{b},c\right\rangle"),
    ([struct("d", {"begChr": "∥", "endChr": "‖"}, e="𝑥")], r"\|x\|"),
    ([struct("d", {"begChr": "$", "endChr": ""}, e="𝑥")], r"\$x"),
    ([struct("d", e=struct("f", {"type": "noBar"}, num="𝑛", den="𝑘"))], r"\binom{n}{k}"),
    ([struct("d", e=struct("box", e=struct("rad", deg="", e="𝑥")))], r"\left(\sqrt{x}\right)"),
])
def test_delimiters(parts, expected):
    assert latex(*parts) == expected


@pytest.mark.parametrize("parts, expected", [
    ([struct("func", fName=p("Var"), e=struct("d", e="𝑋"))], r"\operatorname{Var}(X)"),
    ([struct("func", fName=p("log"), e="𝑥")], r"\log x"),
    ([struct("func", fName=struct("sSub", e=p("log"), sub="2"), e="𝑥")], r"\log_{2}x"),
    ([struct("func", fName=p("lim") + p("sup"), e="𝑥")], r"\limsup x"),
    ([struct("func", fName="𝑓", e="𝑥")], "fx"),
])
def test_functions(parts, expected):
    assert latex(*parts) == expected


# ---- O5: accents, braces, limits ----


@pytest.mark.parametrize("parts, expected", [
    ([struct("acc", {"chr": "\u0302"}, e="𝑥𝑦")], r"\widehat{xy}"),
    ([struct("acc", e="𝑥")], r"\hat{x}"),
    ([struct("acc", {"chr": "\u0305"}, e="𝑌")], r"\bar{Y}"),
    ([struct("acc", {"chr": "\u0305"}, e="𝑋𝑌")], r"\overline{XY}"),
    ([struct("acc", {"chr": "\u20d7"}, e="𝑣")], r"\vec{v}"),
    ([struct("acc", {"chr": "\u0360"}, e="𝑥")], "x"),
    ([struct("acc", {"chr": "\u20db"}, e="𝑥")], r"\overset{\ldots}{x}"),
    ([struct("acc", {"chr": "\u0307"}, e="𝑥𝑦")], r"\dot{xy}"),
    ([struct("bar", {"pos": "top"}, e="𝑌")], r"\overline{Y}"),
    ([struct("bar", e="𝑌")], r"\underline{Y}"),
])
def test_accents(parts, expected):
    assert latex(*parts) == expected


UNDER = struct("groupChr", {"chr": "⏟"}, e="𝑎+𝑏")
ARGMAX = struct("func", fName=struct("limLow", e=p("argmax"), lim="𝜃"), e="𝐿")


@pytest.mark.parametrize("parts, expected", [
    ([struct("limLow", e=UNDER, lim=nor("total cost"))], r"\underbrace{a+b}_{\text{total cost}}"),
    ([struct("limLow", e=UNDER + CTRL, lim=nor("total cost"))], r"\underbrace{a+b}_{\text{total cost}}"),
    ([struct("limUpp", e=struct("groupChr", {"chr": "⏞", "pos": "top"}, e="𝑎+𝑏"), lim="𝑘")], r"\overbrace{a+b}^{k}"),
    ([struct("groupChr", {"chr": "→"}, e="𝑝")], r"\xrightarrow{p}"),
    ([struct("groupChr", {"chr": "→", "pos": "top"}, e="𝑝")], r"\xrightarrow[{p}]{}"),
    ([struct("groupChr", e="𝑝")], r"\underbrace{p}"),
    ([struct("groupChr", {"chr": "⏝"}, e="𝑝")], r"\underset{⏝}{p}"),
    ([struct("groupChr", {"chr": "⏜", "pos": "top"}, e="𝑝")], r"\overset{⏜}{p}"),
    ([struct("limUpp", e="→", lim="𝑑")], r"\overset{d}{\to}"),
    ([struct("func", fName=struct("limLow", e=p("lim"), lim="𝑛→∞"), e="𝑥")], r"\lim_{n\to\infty}x"),
    ([ARGMAX], r"\underset{\theta}{\mathrm{argmax}}L"),
])
def test_braces_and_limits(parts, expected):
    assert latex(*parts) == expected


# ---- O6: arrays, boxes, anything unknown ----


@pytest.mark.parametrize("parts, expected", [
    ([struct("d", {"begChr": "{", "endChr": ""}, e=struct("eqArr", e=["1 & 𝑥>0", "[0] & 𝑥≤0"]))],
     r"\left\{\begin{aligned}1&x>0\\ [0]&x\leq 0\end{aligned}\right."),
    ([struct("d", {"begChr": "[", "endChr": "]"}, e=matrix(["𝑎", "𝑏"], ["[𝑐]", "𝑑"]))],
     r"\left[\begin{matrix}a&b\\ [c]&d\end{matrix}\right]"),
    ([struct("eqArr", e=nor("if & then"))], r"\begin{aligned}\text{if}&\text{then}\end{aligned}"),
    ([struct("eqArr", e=nor("if ") + r("&𝑥") + nor(" & b"))], r"\begin{aligned}\text{if}&x&\text{b}\end{aligned}"),
    ([struct("eqArr", e=struct("box", e="𝑎&𝑏"))], r"\begin{aligned}a\&b\end{aligned}"),
    ([matrix(["𝑎&𝑏"])], r"\begin{matrix}a\&b\end{matrix}"),
])
def test_arrays(parts, expected):
    assert latex(*parts) == expected


FOO = "<m:foo><m:fooPr/><m:e>" + r("𝑎") + "</m:e><m:e>" + r("𝑏") + "</m:e></m:foo>"


@pytest.mark.parametrize("parts, expected", [
    ([struct("box", e="𝑎")], "a"),
    ([struct("borderBox", e="𝑎")], r"\boxed{a}"),
    ([struct("phant", e="𝑎")], "a"),
    ([struct("phant", {"show": "1"}, e="𝑎")], "a"),
    ([struct("phant", {"show": "0"}, e="𝑎")], r"\phantom{a}"),
    ([FOO], "ab"),
    (["<m:box><m:e>" * 2000 + r("𝑥") + "</m:e></m:box>" * 2000], "x"),
    (["<m:foo>" * 2000 + r("$ 𝛽") + "</m:foo>" * 2000], r"\$\beta"),
    (["<m:rad><m:e>" * 60 + r("𝑥") + "</m:e></m:rad>" * 60], r"\sqrt{" * 60 + "x" + "}" * 60),
    (["<m:rad><m:e>" * 61 + r("𝑥") + "</m:e></m:rad>" * 61], r"\sqrt{" * 60 + "x" + "}" * 60),
])
def test_boxes_and_unknown(parts, expected):
    assert latex(*parts) == expected
