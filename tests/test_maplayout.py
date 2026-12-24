"""Where everything on a drawn map stands: the texts, and arrows and verbs that keep clear of each other."""

import json
import math
import random
import time
from pathlib import Path

import pytest

from tutor_any_lecture import maplayout
from tutor_any_lecture.drawing import build_scene
from tutor_any_lecture.maplayout import LABEL_LIMIT, LABEL_SIZE, VERB_LIMIT, VERB_SIZE, text_width, wrap


def sample_map(sample):
    path = Path(maplayout.__file__).parent / "data" / sample / "map.json"
    return json.loads(path.read_text(encoding="utf-8"))


# ---- L2: text --------------------------------------------------------------------


def test_text_width_uses_the_font():
    assert text_width("ab引", 20) == 42.24
    assert text_width("，", 16) == 16.0
    assert text_width("ij", 20) == 8.88
    assert text_width("ｶ", 20) == 12.0  # neither wide nor in the table


def test_wrap_breaks_at_spaces_and_between_wide_characters():
    assert wrap("Effective annual rate of interest compounded", 220, 20) == [
        "Effective annual rate of", "interest compounded"]
    assert wrap("实际年利率与名义利率的比较方法", 220, 20) == ["实际年利率与名义", "利率的比较方法"]
    assert wrap("Itô 引理", 220, 20) == ["Itô 引理"]
    assert wrap("Supercalifragilisticexpialidocious", 220, 20) == ["Supercalifragilisticexpiali", "docious"]
    # a name with hyphens breaks behind one, unless that leaves the line half empty
    assert wrap("lecture-10-program-efficiency", 220, 20) == ["lecture-10-program-", "efficiency"]
    assert wrap("a-Supercalifragilisticexpialidocious", 220, 20) == ["a-Supercalifragilisticexpi", "alidocious"]
    assert wrap("mean/variance_and_efficient_frontier", 220, 20) == ["mean/variance_and_", "efficient_frontier"]


def test_wrap_collapses_whitespace():
    assert wrap("  Effective \n\t annual  ", 220, 20) == ["Effective annual"]


def test_wrap_balances_the_lines():
    assert wrap("Effective coverage falls with price, use does not", 220, 20) == [
        "Effective coverage falls", "with price, use does not"]
    assert wrap("(3) Balance after n years", 220, 20) == ["(3) Balance after n years"]
    assert wrap("Convergence in law of X", 220, 20) == ["Convergence in law of X"]
    assert wrap("把 n 年利息直接相加的错误算法", 220, 20) == ["把 n 年利息直接", "相加的错误算法"]
    assert wrap("Supercalifragilist balanced balanced is", 220, 20) == [
        "Supercalifragilist", "balanced balanced is"]
    assert wrap("Supercalifragilistics rebalanced lines of text it is", 220, 20) == [
        "Supercalifragilistics", "rebalanced", "lines of text it is"]
    assert wrap("repeats the step of", 160, 16) == ["repeats the step of"]
    assert wrap("if replaced by another place, brings a result that", 160, 16) == [
        "if replaced by", "another place,", "brings a result that"]


def test_wrap_avoids_a_last_line_of_one_or_two_characters():
    assert wrap("复利与连续复利的终值公式", 220, 20) == ["复利与连续复", "利的终值公式"]
    assert wrap("(7) 把 n 年利息直接相加", 220, 20) == ["(7) 把 n 年利息直接相加"]
    assert wrap("a characteristics is", 220, 20) == ["a characteristics is"]
    assert wrap("a counterrevolutionaries is", 220, 20) == ["a", "counterrevolutionaries is"]
    assert wrap("S" * 37, 220, 20) == ["S" * 16, "S" * 16, "S" * 5]
    assert wrap("a " + "S" * 19, 220, 20) == ["a", "S" * 16, "SSS"]
    assert wrap("Supercalifragilist of", 220, 20) == ["Supercalifragilist of"]
    assert wrap("S" * 16 + " of", 220, 20) == ["S" * 16, "of"]  # there is no other break


def test_wrap_of_a_very_long_label():
    text = "复利" * 200
    start = time.perf_counter()
    lines = wrap(text, 220, 20)
    assert time.perf_counter() - start < 2
    assert len(lines) == 37
    assert "".join(lines) == text
    assert max(text_width(line, 20) for line in lines) <= 220


def test_wrap_with_a_limit_below_three_characters():
    assert wrap("abcde", 24, 20) == ["ab", "cd", "e"]
    assert wrap("利息", 10, 20) == ["利", "息"]


@pytest.mark.parametrize("sample", ["sample", "sample-zh"])
def test_sample_maps_have_no_stray_last_line(sample):
    m = sample_map(sample)
    labels = [f"({n['order']}) {n['label']}" if "order" in n else n["label"] for n in m["nodes"]]
    wrapped = [wrap(label, LABEL_LIMIT, LABEL_SIZE) for label in labels]
    wrapped += [wrap(e["verb"], VERB_LIMIT, VERB_SIZE) for e in m["edges"]]
    broken = [lines for lines in wrapped if len(lines) > 1]
    if sample == "sample-zh":  # a longer Chinese label would be broken by width, inside a word
        assert [lines for lines in wrapped[:len(labels)] if len(lines) > 1] == []
    else:
        assert broken
    assert [lines for lines in broken if len(lines[-1].replace(" ", "")) <= 2] == []


# ---- L4: random maps -------------------------------------------------------------

ENGLISH_LABELS = [
    "sunk cost effect", "selection bias", "present value of a perpetuity", "law of large numbers",
    "randomized evaluation", "external validity", "maximum likelihood estimator", "a free net costs the donor more",
    "Bayes' rule", "variance of the sample mean", "quicksort's worst case",
    "the counterfactual: same place, other price", "entitlement effect", "hash collision", "pivot",
    "demand falls with price",
]
ENGLISH_VERBS = [
    "is", "needs", "leads to", "is used in", "fails when", "argues against", "is first tested by",
    "if replaced by another place, brings", "shows that",
]
CHINESE_LABELS = [
    "沉没成本效应", "选择偏误", "永续年金的现值", "大数定律", "随机对照实验", "外部有效性", "极大似然估计量",
    "免费蚊帐让捐助方付出更多", "贝叶斯公式", "样本均值的方差", "快速排序的最坏情形", "反事实:同一地区,另一个价格",
]
CHINESE_VERBS = ["是", "需要", "推出", "用于", "在何时失效", "反驳", "由它首先检验", "换成另一个地区之后会带来"]
KINDS = ["definition", "theorem", "method", "example", "pitfall"]


def rnd(seed, hard=False):
    """A random map of one view: 5 to 12 nodes, 3 to 8 of them on the main line, 0 to 3 extra links.

    ``hard``: 1 to 12 nodes; stars, no main line, nodes without a link, two links between the same
    two nodes, Chinese labels, one long word. Every draw stands in a fixed order: a seed is a map.
    """
    r = random.Random(seed)
    chinese = hard and r.random() < 0.3
    labels = CHINESE_LABELS if chinese else ENGLISH_LABELS
    verbs = CHINESE_VERBS if chinese else ENGLISH_VERBS
    if hard and not chinese:
        labels = [*labels, "Supercalifragilisticexpialidocious", "x"]
    count = r.randint(1 if hard else 5, 12)
    main = r.randint(0 if hard else 3, min(8, count))

    nodes, edges = [], []
    for i in range(count):
        node = {"id": f"n{i}", "label": r.choice(labels), "type": r.choice(KINDS)}
        if i < main:
            node["order"] = i + 1
        nodes.append(node)

    def link(a, b):
        edges.append({"from": f"n{a}", "to": f"n{b}", "verb": r.choice(verbs)})

    for i in range(main - 1):
        if r.random() < 0.95:
            link(i, i + 1)
    star = r.randrange(count) if hard and r.random() < 0.3 else None
    for i in range(main, count):
        if (hard and r.random() < 0.15) or i == 0:
            continue  # a node without a link, unless a later one reaches it
        if star is not None and star != i:
            j = star
        elif r.random() < 0.35 or not main:
            j = r.randrange(0, i)
        else:
            j = r.randrange(0, main)
        if r.random() < 0.5:
            link(i, j)
        else:
            link(j, i)
    for _ in range(r.choice([0, 0, 1, 1, 2, 3]) if count > 1 else 0):
        a, b = r.sample(range(count), 2)
        twice_allowed = hard and r.random() < 0.3
        if twice_allowed or not any({e["from"], e["to"]} == {f"n{a}", f"n{b}"} for e in edges):
            link(a, b)
    return {"nodes": nodes, "edges": edges}


# ---- L4: what is wrong in a drawing ------------------------------------------------
# The geometry is written out here once more, so that a slip in the layout's own cannot hide a fault.


def box_of(element, pad=0):
    """Left, top, right, bottom, moved outward by ``pad``."""
    x, y = element["x"], element["y"]
    return x - pad, y - pad, x + element["width"] + pad, y + element["height"] + pad


def meet(r, s):
    return r[0] < s[2] and s[0] < r[2] and r[1] < s[3] and s[1] < r[3]


def runs_of(arrow):
    """The arrow's runs from corner to corner, in the drawing's coordinates."""
    points = [(arrow["x"] + x, arrow["y"] + y) for x, y in arrow["points"]]
    return list(zip(points, points[1:]))


def through(run, rect):
    """Whether part of the run lies inside the rectangle."""
    start, end = 0.0, 1.0  # the part of the run that is still inside
    for axis in (0, 1):
        low, high = rect[axis], rect[axis + 2]
        at, by = run[0][axis], run[1][axis] - run[0][axis]
        if abs(by) < 1e-9:
            if not low < at < high:
                return False
            continue
        enters, leaves = sorted(((low - at) / by, (high - at) / by))
        start, end = max(start, enters), min(end, leaves)
        if start >= end:
            return False
    return True


def cross(run, other):
    def side(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])

    (a, b), (c, d) = run, other
    return side(a, b, c) * side(a, b, d) < 0 and side(c, d, a) * side(c, d, b) < 0


def doubled(run, other):
    """Whether two level or two upright runs lie on each other, or nearly, over more than 12 points."""
    for across, along in ((0, 1), (1, 0)):
        same_way = all(abs(r[0][across] - r[1][across]) < 1 for r in (run, other))
        if same_way and abs(run[0][across] - other[0][across]) < 7:
            low = max(min(p[along] for p in r) for r in (run, other))
            high = min(max(p[along] for p in r) for r in (run, other))
            return high - low > 12
    return False


def touches_its_own_verb(runs, label):
    """Whether a run other than the one the verb stands on passes through the verb."""
    x, y = (label[0] + label[2]) / 2, (label[1] + label[3]) / 2
    middle = (x - 2, y - 2, x + 2, y + 2)
    return any(
        through(run, label) and not through(run, middle)
        and not all(abs(px - x) < 1 or abs(py - y) < 1 for px, py in run)
        for run in runs
    )


def free_line(point, label):
    """How far an arrow's end lies outside its verb."""
    x, y = point
    return max(label[0] - x, x - label[2], label[1] - y, y - label[3])


def faults(scene):
    """What is wrong in a drawn scene, counted by kind; only ``crossings`` are allowed."""
    by_id = {e["id"]: e for e in scene["elements"]}
    nodes = [e for e in scene["elements"] if "node" in (e.get("customData") or {})]
    arrows = [e for e in scene["elements"] if e["type"] == "arrow"]
    drawn = [(a, runs_of(a), box_of(by_id[a["boundElements"][0]["id"]], -1)) for a in arrows]
    out = dict.fromkeys(("through", "label_on_node", "label_on_label", "line_on_label", "own", "cramped",
                         "doubled", "node_on_node", "crossings"), 0)
    for n, (arrow, runs, label) in enumerate(drawn):
        ends = (arrow["startBinding"]["elementId"], arrow["endBinding"]["elementId"])
        for node in nodes:
            # An arrow may run up to its own box, and into the corner of the frame of its own ellipse.
            if node["id"] not in ends:
                out["through"] += any(through(run, box_of(node, -1)) for run in runs)
            elif node["type"] != "ellipse":
                out["through"] += any(through(run, box_of(node, -14)) for run in runs)
            out["label_on_node"] += meet(label, box_of(node, -1))
        out["own"] += touches_its_own_verb(runs, label)
        out["cramped"] += free_line(runs[0][0], label) < 8 or free_line(runs[-1][1], label) < 24
        for _, other_runs, other_label in drawn[:n]:
            pairs = [(run, other) for run in runs for other in other_runs]
            out["label_on_label"] += meet(label, other_label)
            out["line_on_label"] += any(through(run, other_label) for run in runs)
            out["line_on_label"] += any(through(run, label) for run in other_runs)
            out["doubled"] += any(doubled(*pair) for pair in pairs)
            out["crossings"] += sum(cross(*pair) for pair in pairs)
    for n, node in enumerate(nodes):
        out["node_on_node"] += sum(meet(box_of(node), box_of(other)) for other in nodes[:n])
    return out


def test_faults_are_found():
    """The counter itself: one drawing with every fault, put together by hand."""
    def box(name, x, y, w=100, h=50, kind="rectangle"):
        return {"id": name, "type": kind, "x": x, "y": y, "width": w, "height": h, "customData": {"node": name}}

    def arrow(name, start, end, points, label):
        x, y = points[0]
        x0, y0, w, h = label
        return [
            {"id": name, "type": "arrow", "x": x, "y": y, "points": [[px - x, py - y] for px, py in points],
             "startBinding": {"elementId": start}, "endBinding": {"elementId": end},
             "boundElements": [{"type": "text", "id": f"{name}-text"}]},
            {"id": f"{name}-text", "type": "text", "x": x0, "y": y0, "width": w, "height": h},
        ]

    a, b, c = box("a", 0, 0), box("b", 400, 0), box("c", 200, 0)
    fine = arrow("e", "a", "b", [(106, 25), (394, 25)], (220, 15, 60, 20))
    clean = dict.fromkeys(faults({"elements": []}), 0)
    assert faults({"elements": [a, b, *fine]}) == clean
    assert faults({"elements": [a, b, c, *fine]}) == {**clean, "through": 1, "label_on_node": 1}
    assert faults({"elements": [a, box("d", 50, 20)]}) == {**clean, "node_on_node": 1}
    short = arrow("e", "a", "b", [(106, 25), (394, 25)], (320, 15, 60, 20))
    assert faults({"elements": [a, b, *short]}) == {**clean, "cramped": 1}
    upright = arrow("f", "a", "b", [(150, -100), (150, 200)], (140, 100, 20, 20))
    assert faults({"elements": [a, b, *fine, *upright]}) == {**clean, "crossings": 1}
    over = arrow("f", "a", "b", [(250, -100), (250, 200)], (240, 100, 20, 20))
    assert faults({"elements": [a, b, *fine, *over]}) == {**clean, "crossings": 1, "line_on_label": 1}
    beside = arrow("f", "a", "b", [(106, 30), (394, 30)], (220, 20, 60, 20))
    assert faults({"elements": [a, b, *fine, *beside]}) == {
        **clean, "doubled": 1, "label_on_label": 1, "line_on_label": 2}
    back = arrow("f", "a", "b", [(106, 25), (394, 25), (394, 32), (106, 32)], (220, 15, 60, 20))
    assert faults({"elements": [a, b, *back]}) == {**clean, "own": 1}


MAPS = [
    *(pytest.param(sample_map(s), id=s) for s in ("sample", "sample-zh")),
    *(pytest.param(rnd(seed), id=f"rnd-{seed}") for seed in range(30)),
    *(pytest.param(rnd(seed, hard=True), id=f"hard-{seed}") for seed in range(20)),
]


@pytest.mark.parametrize("m", MAPS)
def test_no_arrow_and_no_verb_covers_anything(m):
    found = faults(build_scene(m))
    del found["crossings"]
    assert found == dict.fromkeys(found, 0)


@pytest.mark.parametrize("seed", [148, 330, 478, 731])
def test_every_place_of_a_verb_has_its_line(seed):
    found = faults(build_scene(rnd(seed, hard=True)))
    del found["crossings"]
    assert found == dict.fromkeys(found, 0)


@pytest.mark.parametrize("m", MAPS[:22])
def test_the_verb_stands_where_excalidraw_puts_it(m):
    scene = build_scene(m)
    labels = {e["containerId"]: e for e in scene["elements"] if e["type"] == "text" and e["containerId"]}
    for arrow in (e for e in scene["elements"] if e["type"] == "arrow"):
        points, label = arrow["points"], labels[arrow["id"]]
        half = len(points) // 2
        middle = points[half]
        if len(points) % 2 == 0:
            middle = [(a + b) / 2 for a, b in zip(points[half - 1], points[half])]
        assert label["x"] + label["width"] / 2 == pytest.approx(arrow["x"] + middle[0], abs=0.02)
        assert label["y"] + label["height"] / 2 == pytest.approx(arrow["y"] + middle[1], abs=0.02)


@pytest.mark.parametrize("m, name, points", [
    (rnd(9), "edge-12", [[0, 0], [521, 0], [521, 479.42], [521, 958.83], [17, 958.83]]),
    (rnd(255, hard=True), "edge-6", [[0, 0], [6, 0], [6, 40.92], [6, 163.67], [0, 163.67]]),
], ids=["rnd-9", "hard-255"])
def test_equal_costs_take_the_first_route(m, name, points):
    (arrow,) = (e for e in build_scene(m)["elements"] if e["id"] == name)
    assert arrow["points"] == points


# ---- L4: arrows of the tree --------------------------------------------------------


def node(node_id, kind="definition", **extra):
    return {"id": node_id, "label": node_id.upper(), "type": kind, **extra}


def edge(src, dst, verb="uses"):
    return {"from": src, "to": dst, "verb": verb}


def test_children_of_one_node_have_arrows_of_their_own():
    children = "pqrstu"
    m = {"nodes": [node("a", order=1), *(node(c) for c in children)],
         "edges": [edge("a", c) if n % 2 else edge(c, "a") for n, c in enumerate(children)]}
    scene = build_scene(m)
    found = faults(scene)
    assert found == dict.fromkeys(found, 0)
    outward = {}  # child -> its arrow from the parent to the child, whichever way it points
    for arrow in (e for e in scene["elements"] if e["type"] == "arrow"):
        points = [(arrow["x"] + x, arrow["y"] + y) for x, y in arrow["points"]]
        ends = arrow["customData"]
        outward[ends["to"] if ends["from"] == "a" else ends["from"]] = points if ends["from"] == "a" else points[::-1]
    ports = [outward[c][0][1] for c in children]
    lanes = [outward[c][1][0] for c in children]
    assert ports == sorted(ports) and len(set(ports)) == 6  # the outermost child has the outermost place ...
    assert lanes == pytest.approx([lanes[0], lanes[0] + 16, lanes[0] + 32, lanes[0] + 32, lanes[0] + 16, lanes[0]])
    tops = {e["customData"]["node"]: e for e in scene["elements"] if "node" in (e.get("customData") or {})}
    for c in children:
        assert outward[c][-1][1] == pytest.approx(tops[c]["y"] + tops[c]["height"] / 2, abs=0.02)


@pytest.mark.parametrize("verb", ["uses", "is first tested by"])
@pytest.mark.parametrize("outward", [True, False])
def test_line_stays_free_on_both_sides_of_the_verb(verb, outward):
    links = [edge("a", c, verb) if outward else edge(c, "a", verb) for c in "pq"]
    scene = build_scene({"nodes": [node("a", order=1), node("p"), node("q")], "edges": links})
    labels = {e["containerId"]: box_of(e) for e in scene["elements"] if e["type"] == "text" and e["containerId"]}
    for arrow in (e for e in scene["elements"] if e["type"] == "arrow"):
        runs, label = runs_of(arrow), labels[arrow["id"]]
        run = next(r for r in runs if through(r, label))
        level = [p for r in runs for p in r if abs(p[1] - run[0][1]) < 0.02]
        left, right = min(p[0] for p in level), max(p[0] for p in level)
        tail, head = (label[0] - left, right - label[2]) if outward else (right - label[2], label[0] - left)
        assert tail >= 16 - 0.02 and head >= 34 - 0.02


# ---- maps at the edge ----------------------------------------------------------------


@pytest.mark.parametrize("m", [
    {"nodes": [], "edges": []},
    {"nodes": [node("a")], "edges": []},
    {"nodes": [node("a", "example", order=1)], "edges": [edge("a", "a")]},
    {"nodes": [node("a"), node("b")], "edges": [edge("a", "b"), edge("a", "b"), edge("b", "a", "needs")]},
    {"nodes": [node("a", order=1), node("b", order=2)], "edges": [edge("a", "b"), edge("b", "a", "needs")]},
    {"nodes": [{**node("a"), "label": "沉没成本效应与选择偏误"}, {**node("b"), "label": "W" * 40}],
     "edges": [edge("a", "b", "推出")]},
], ids=["empty", "one-node", "self-link", "three-links", "both-ways", "wide-and-long"])
def test_small_maps_are_drawn(m):
    scene = build_scene(m)
    found = faults(scene)
    del found["crossings"]
    assert found == dict.fromkeys(found, 0)
    assert all(math.isfinite(e[k]) for e in scene["elements"] for k in ("x", "y", "width", "height"))
    drawn = [e for e in scene["elements"] if e["type"] == "arrow"]
    assert len(drawn) == sum(e["from"] != e["to"] for e in m["edges"])
