import base64
import hashlib
import html
import io
import json
import re
import urllib.parse
import urllib.request
from pathlib import Path

import pytest
from PIL import Image

from conftest import fx, needs_to_draw
from tutor_any_lecture import drawing, headless, render_assets
from tutor_any_lecture.cli import main
from tutor_any_lecture.drawing import build_scene
from tutor_any_lecture.palette import load_palette

KIND_STYLES = {
    "definition": ("rectangle", 2, "solid", None),
    "theorem": ("rectangle", 4, "solid", None),
    "method": ("rectangle", 2, "solid", {"type": 3}),
    "example": ("ellipse", 2, "solid", None),
    "pitfall": ("rectangle", 2, "dashed", None),
    "question": ("rectangle", 2, "dotted", {"type": 3}),
}
COMMON_KEYS = {
    "id", "type", "x", "y", "width", "height", "angle", "strokeColor", "backgroundColor", "fillStyle",
    "strokeWidth", "strokeStyle", "roughness", "opacity", "groupIds", "frameId", "roundness", "seed",
    "version", "versionNonce", "isDeleted", "boundElements", "updated", "link", "locked",
}
TEXT_KEYS = {"text", "originalText", "fontSize", "fontFamily", "lineHeight", "textAlign", "verticalAlign", "containerId"}
ARROW_KEYS = {"points", "startBinding", "endBinding", "startArrowhead", "endArrowhead", "lastCommittedPoint"}


def node(node_id, kind="definition", label=None, **extra):
    return {"id": node_id, "label": label or node_id.upper(), "type": kind, **extra}


def edge(src, dst, verb="uses"):
    return {"from": src, "to": dst, "verb": verb}


def shape(scene, node_id):
    return next(e for e in scene["elements"] if (e.get("customData") or {}).get("node") == node_id)


def by_id(scene, element_id):
    return next(e for e in scene["elements"] if e["id"] == element_id)


def node_shapes(scene):
    return [e for e in scene["elements"] if "node" in (e.get("customData") or {})]


def arrows(scene):
    return [e for e in scene["elements"] if e["type"] == "arrow"]


def legend(scene):
    return [e for e in scene["elements"] if e["id"].startswith("legend-")]


def style(element):
    return (element["type"], element["strokeWidth"], element["strokeStyle"], element["roundness"])


def size(element):
    return (element["width"], element["height"])


def right(element):
    return element["x"] + element["width"]


def bottom(element):
    return element["y"] + element["height"]


def centre(element):
    return (element["x"] + element["width"] / 2, element["y"] + element["height"] / 2)


def overlap(a, b):
    return a["x"] < right(b) and b["x"] < right(a) and a["y"] < bottom(b) and b["y"] < bottom(a)


def approx(value):
    return pytest.approx(value, abs=0.02)


# ---- L2: boxes and the layout ------------------------------------------------------


def test_box_sizes():
    for kind, expected in (("definition", (120, 55)), ("example", (156, 78))):
        scene = build_scene({"nodes": [node("i", kind, "Interest")], "edges": []})
        assert size(shape(scene, "i")) == expected
    scene = build_scene({"nodes": [node("i", "definition", "Interest", order=1)], "edges": []})
    assert size(shape(scene, "i")) == (139, 55)


def test_main_line_runs_down_in_order():
    m = {
        "nodes": [node("a", order=3), node("b", order=1), node("c", order=2)],
        "edges": [edge("b", "c"), edge("c", "a")],
    }
    scene = build_scene(m)
    shapes = [shape(scene, i) for i in ("b", "c", "a")]
    assert [s["id"] for s in shapes] == ["node-1", "node-2", "node-3"]
    assert len({centre(s)[0] for s in shapes}) == 1
    for above, below in zip(shapes, shapes[1:]):
        assert below["y"] == approx(bottom(above) + 90)


def test_children_stand_beside_their_parent():
    m = {
        "nodes": [
            node("a", order=1, label="Present value"),
            node("b", order=2, label="Rate"),
            node("x", "example"),
            node("y", "pitfall"),
            node("z", "method"),
            node("w"),
        ],
        "edges": [edge("x", "a"), edge("b", "y"), edge("y", "z")],
    }
    scene = build_scene(m)
    a, b, x, y, z, w = (shape(scene, i) for i in "abxyzw")
    assert x["x"] == y["x"] >= max(right(a), right(b)) + 150
    assert z["x"] >= max(right(x), right(y)) + 150
    assert centre(x)[1] == approx(centre(a)[1])
    assert centre(y)[1] == approx(centre(b)[1]) and centre(z)[1] == approx(centre(y)[1])
    assert w["y"] == approx(max(bottom(s) for s in (a, b, x, y, z)) + 90)
    shapes = node_shapes(scene)
    assert not any(overlap(p, q) for n, p in enumerate(shapes) for q in shapes[n + 1:])


def test_children_are_stacked_and_centred_on_their_parent():
    m = {"nodes": [node("a", order=1), node("p"), node("q"), node("r")],
         "edges": [edge("a", "p"), edge("q", "a"), edge("a", "r")]}
    scene = build_scene(m)
    a, p, q, r = (shape(scene, i) for i in "apqr")
    assert centre(q)[1] == approx(centre(a)[1])
    assert (q["y"], r["y"]) == (approx(bottom(p) + 36), approx(bottom(q) + 36))
    assert a["height"] == 55  # three arrows find a place on its side
    m["nodes"].append(node("s"))
    m["edges"].append(edge("a", "s"))
    assert shape(build_scene(m), "a")["height"] > 55  # four need a higher box


def test_linked_children_follow_each_other():
    m = {"nodes": [node("a", order=1), node("p"), node("q"), node("r")],
         "edges": [edge("a", "p"), edge("a", "q"), edge("a", "r"), edge("p", "r", "leads to")]}
    scene = build_scene(m)
    p, q, r = (shape(scene, i) for i in "pqr")
    upper, lower = sorted((p, r), key=lambda s: s["y"])
    assert not upper["y"] < q["y"] < lower["y"]
    assert lower["y"] == approx(bottom(upper) + 2 * (6 + 28) + 20)  # room for the verb and its line
    link = next(a for a in arrows(scene) if a["customData"] == {"from": "p", "to": "r"})
    assert {x for x, _ in link["points"]} == {0}


def test_the_gap_on_the_main_line_grows_with_the_verb():
    m = {"nodes": [node("a", order=1), node("b", order=2)],
         "edges": [edge("a", "b", "if replaced by another place, brings a result that")]}
    scene = build_scene(m)
    verb = by_id(scene, arrows(scene)[0]["boundElements"][0]["id"])
    assert verb["height"] == 60
    assert shape(scene, "b")["y"] == approx(bottom(shape(scene, "a")) + 2 * (6 + 28) + 60)


def test_a_view_without_a_main_line_is_headed_by_its_hub():
    m = {
        "nodes": [node("p"), node("q"), node("hub"), node("r"), node("u"), node("v")],
        "edges": [edge("p", "hub"), edge("hub", "q"), edge("r", "hub"), edge("v", "u")],
    }
    scene = build_scene(m)
    hub, p, q, r, u, v = (shape(scene, i) for i in ("hub", "p", "q", "r", "u", "v"))
    assert hub["id"] == "node-1"
    assert p["x"] == q["x"] == r["x"] >= right(hub) + 150
    # The other piece has a row of its own in column 0, headed by its first node.
    assert (u["id"], centre(u)[0]) == ("node-2", centre(hub)[0])
    assert u["y"] >= bottom(hub) + 90
    assert v["x"] == p["x"]
    pair = build_scene({"nodes": [node("s"), node("t")], "edges": [edge("t", "s")]})
    assert shape(pair, "s")["id"] == "node-1"  # as many links each: the first in map.json


def test_nodes_without_links_stand_in_rows_of_three():
    m = {"nodes": [node(i, label="Same") for i in ("p", "q", "r", "s")], "edges": []}
    scene = build_scene(m)
    p, q, r, s = (shape(scene, i) for i in "pqrs")
    assert p["y"] == q["y"] == r["y"] == 0
    assert (q["x"], r["x"]) == (approx(right(p) + 60), approx(right(q) + 60))
    assert s["x"] == p["x"] == 0
    assert s["y"] == approx(bottom(p) + 60)


def test_view_draws_only_its_nodes():
    m = {
        "nodes": [node("a", order=1), node("b", order=2), node("c", "example")],
        "edges": [edge("a", "b"), edge("b", "c")],
        "views": [{"id": "v1", "nodes": ["a", "c"]}, {"id": "v2", "nodes": ["b", "c"]}],
    }
    scene = build_scene(m, "v1")
    assert sorted(s["customData"]["node"] for s in node_shapes(scene)) == ["a", "c"]
    assert arrows(scene) == []
    with pytest.raises(ValueError, match="unknown view: nope"):
        build_scene(m, "nope")


# ---- S1: kinds, key, colours ------------------------------------------------------


def test_kinds_are_told_apart_by_shape_and_stroke():
    m = {"nodes": [node(kind[:3], kind) for kind in KIND_STYLES], "edges": []}
    scene = build_scene(m)
    tuples = []
    for kind, expected in KIND_STYLES.items():
        found = style(shape(scene, kind[:3]))
        assert found == expected
        tuples.append(found)
    assert len({repr(t) for t in tuples}) == len(KIND_STYLES) == 6
    ink = load_palette()["ink"]
    assert all(e["strokeColor"] == ink for e in scene["elements"])


def test_key_nodes_get_the_highlight_fill(monkeypatch):
    m = {"nodes": [node("k", key=True), node("f", key=False), node("n")], "edges": [edge("k", "f")]}
    palette = load_palette()
    scene = build_scene(m)
    assert shape(scene, "k")["backgroundColor"] == palette["highlight"]
    assert shape(scene, "f")["backgroundColor"] == "transparent"
    assert shape(scene, "n")["backgroundColor"] == "transparent"
    assert scene["appState"]["viewBackgroundColor"] == palette["paper"]

    other = dict(palette, ink="#010203", highlight="#040506", paper="#070809")
    monkeypatch.setattr(drawing, "load_palette", lambda: other)
    scene = build_scene(m)
    assert all(e["strokeColor"] == "#010203" for e in scene["elements"])
    assert shape(scene, "k")["backgroundColor"] == "#040506"
    assert scene["appState"]["viewBackgroundColor"] == "#070809"


# ---- S2: edges ----------------------------------------------------------------------


def test_edges_are_bound_arrows_with_the_verb():
    m = {"nodes": [node("a", order=1), node("b", order=2)], "edges": [edge("b", "a", "grows faster than")]}
    scene = build_scene(m)
    a, b = shape(scene, "a"), shape(scene, "b")
    (arrow,) = arrows(scene)
    start = (arrow["x"], arrow["y"])
    end = (arrow["x"] + arrow["points"][-1][0], arrow["y"] + arrow["points"][-1][1])
    assert start == (approx(centre(b)[0]), approx(b["y"] - 6))
    assert end[1] == approx(bottom(a) + 6)
    assert arrow["startBinding"] == {"elementId": b["id"], "focus": 0, "gap": 6}
    assert arrow["endBinding"] == {"elementId": a["id"], "focus": 0, "gap": 6}
    assert {"type": "arrow", "id": arrow["id"]} in a["boundElements"]
    assert {"type": "arrow", "id": arrow["id"]} in b["boundElements"]
    assert (arrow["strokeWidth"], arrow["strokeStyle"], arrow["roundness"]) == (2, "solid", None)
    assert (arrow["startArrowhead"], arrow["endArrowhead"], arrow["lastCommittedPoint"]) == (None, "arrow", None)
    (label_link,) = arrow["boundElements"]
    label = by_id(scene, label_link["id"])
    assert label["originalText"] == "grows faster than"
    assert label["containerId"] == arrow["id"]
    assert label["fontSize"] == 16


def test_skip_edges_go_round_the_column():
    m = {
        "nodes": [node("p", order=1), node("q", order=2), node("r", order=3)],
        "edges": [edge("p", "q"), edge("p", "r", "leads to")],
    }
    scene = build_scene(m)
    skip = next(a for a in arrows(scene) if a["customData"] == {"from": "p", "to": "r"})
    x = [skip["x"] + px for px, _ in skip["points"]]
    y = [skip["y"] + py for _, py in skip["points"]]
    p, r = shape(scene, "p"), shape(scene, "r")
    leftmost = min(s["x"] for s in node_shapes(scene))
    assert (x[0], x[-1]) == (approx(p["x"] - 6), approx(r["x"] - 6))  # out and in on the left side
    assert p["y"] < y[0] < bottom(p) and r["y"] < y[-1] < bottom(r)
    label = by_id(scene, skip["boundElements"][0]["id"])
    lane = centre(label)[0]
    assert lane == approx(min(x)) and right(label) < leftmost
    assert all(px == approx(lane) for px in x[1:-1])
    plain = next(a for a in arrows(scene) if a["customData"] == {"from": "p", "to": "q"})
    assert len(plain["points"]) == 2


def test_self_edge_is_not_drawn():
    m = {"nodes": [node("a", order=1)], "edges": [edge("a", "a")]}
    scene = build_scene(m)
    assert arrows(scene) == []
    assert shape(scene, "a")["boundElements"] == [{"type": "text", "id": "node-1-text"}]


# ---- F1: the scene ------------------------------------------------------------------


def test_scene_is_a_complete_excalidraw_file():
    m = {
        "nodes": [
            node("a", order=1, key=True), node("b", "theorem", order=2), node("c", "method", order=3),
            node("x", "example"), node("y", "pitfall"), node("loose"),
        ],
        "edges": [edge("a", "b"), edge("a", "c", "leads to"), edge("x", "b", "illustrates"), edge("y", "c")],
    }
    scene = build_scene(m)
    assert set(scene) == {"type", "version", "source", "elements", "appState", "files"}
    assert (scene["type"], scene["version"], scene["source"], scene["files"]) == (
        "excalidraw", 2, "tutor-any-lecture", {})
    assert scene["appState"] == {"viewBackgroundColor": load_palette()["paper"], "gridSize": None}
    elements = scene["elements"]
    ids = [e["id"] for e in elements]
    assert len(set(ids)) == len(ids)
    assert all(re.fullmatch(r"[A-Za-z0-9-]+", i) for i in ids)
    assert [e["seed"] for e in elements] == list(range(1, len(elements) + 1))
    index = {e["id"]: e for e in elements}
    for e in elements:
        assert COMMON_KEYS <= set(e), e["id"]
        assert (e["version"], e["versionNonce"], e["updated"], e["angle"], e["groupIds"], e["frameId"],
                e["isDeleted"], e["link"], e["locked"]) == (1, 0, 1, 0, [], None, False, None, False)
        assert (e["fillStyle"], e["roughness"], e["opacity"]) == ("solid", 1, 100)
        if e["type"] == "text":
            assert TEXT_KEYS <= set(e)
            assert e["boundElements"] is None
            assert (e["fontFamily"], e["lineHeight"]) == (2, 1.25)
            assert e["text"].replace("\n", " ") == " ".join(e["originalText"].split())
            if e["containerId"] is not None:
                container = index[e["containerId"]]
                assert {"type": "text", "id": e["id"]} in container["boundElements"]
                assert container["boundElements"][0] == {"type": "text", "id": e["id"]}
        else:
            assert isinstance(e["boundElements"], list)
        if e["type"] == "arrow":
            assert ARROW_KEYS <= set(e)
            for binding in (e["startBinding"], e["endBinding"]):
                assert {"type": "arrow", "id": e["id"]} in index[binding["elementId"]]["boundElements"]
        for link in e["boundElements"] or []:
            target = index[link["id"]]
            if link["type"] == "text":
                assert target["containerId"] == e["id"]
            else:
                assert e["id"] in (target["startBinding"]["elementId"], target["endBinding"]["elementId"])
    # node shapes and their texts first, in layout order; then arrows and labels; then the legend
    groups = [i.split("-")[0] for i in ids]
    assert groups == sorted(groups, key=["node", "edge", "legend"].index)
    assert all(ids[n + 1] == ids[n] + "-text" for n in range(0, len(ids), 2))
    assert [shape(scene, i)["id"] for i in ("a", "b", "c", "loose", "x", "y")] == [
        f"node-{k}" for k in range(1, 7)]


# ---- the command (F2, C1, K2, S3) ----------------------------------------------------


def render_argv(unit, *extra):
    return ["map", "render", "--unit", str(unit), "--no-png", *extra]


def unit_at(tmp_path, week=1):
    return tmp_path / "课程 资料" / f"第{week}周"


def write_map(unit, m):
    unit.mkdir(parents=True, exist_ok=True)
    text = json.dumps(m, ensure_ascii=False, indent=2) + "\n"
    (unit / "map.json").write_text(text, encoding="utf-8", newline="\n")


def write_plan(unit, language):
    plan = json.loads(fx("units", "ok", "plan.json").read_text(encoding="utf-8"))
    plan["note_language"] = language
    text = json.dumps(plan, ensure_ascii=False, indent=2) + "\n"
    (unit / "plan.json").write_text(text, encoding="utf-8", newline="\n")


def read_scene(path):
    return json.loads(path.read_text(encoding="utf-8"))


def map_with_edge(verb):
    return {
        "nodes": [
            {"id": "a", "label": "A", "type": "definition"},
            {"id": "b", "label": "B", "type": "method"},
        ],
        "edges": [{"from": "a", "to": "b", "verb": verb}],
    }


def map_with_views():
    m = map_with_edge("uses")
    m["nodes"][0]["order"] = 1
    m["nodes"].append(node("c", "example"))
    m["edges"].append(edge("b", "c", "shows"))
    m["views"] = [{"id": "a", "nodes": ["a", "b"]}, {"id": "b", "nodes": ["b", "c"]}]
    return m


DUPLICATE_ORDER = {"nodes": [node("a", order=1), node("b", order=1)], "edges": [edge("a", "b")]}


@pytest.mark.parametrize("m", [{"nodes": 5}, map_with_edge(""), DUPLICATE_ORDER],
                         ids=["schema", "no-verb", "duplicate-order"])
def test_render_checks_the_map_like_mermaid(tmp_path, capsys, m):
    drawn, exported = unit_at(tmp_path, 1), unit_at(tmp_path, 2)
    write_map(drawn, m)
    write_map(exported, m)
    capsys.readouterr()
    render_code = main(render_argv(drawn))
    render = capsys.readouterr()
    mermaid_code = main(["map", "mermaid", "--unit", str(exported)])
    mermaid = capsys.readouterr()
    assert render_code == mermaid_code == 1
    assert render.err == mermaid.err and render.err
    assert render.out == mermaid.out == ""
    for unit in (drawn, exported):
        assert list(unit.glob("*.excalidraw*")) == [] and list(unit.glob("*.mmd")) == []


def test_legend_names_the_kinds_that_occur(tmp_path, capsys):
    m = {"nodes": [node("a", order=1), node("x", "example", label="A long example label to wrap")],
         "edges": [edge("x", "a")]}

    def legend_of(unit):
        assert main(render_argv(unit, "--force")) == 0
        return legend(read_scene(unit / "map.excalidraw"))

    unit = unit_at(tmp_path)
    write_map(unit, m)
    english = ["definition", "example"]
    assert [e["text"] for e in legend_of(unit) if e["type"] == "text"] == english
    write_plan(unit, "zh")
    assert [e["text"] for e in legend_of(unit) if e["type"] == "text"] == ["定义", "例子"]
    write_plan(unit, "de")
    assert [e["text"] for e in legend_of(unit) if e["type"] == "text"] == ["Definition", "Beispiel"]
    write_plan(unit, "ja")
    assert [e["text"] for e in legend_of(unit) if e["type"] == "text"] == english
    (unit / "plan.json").unlink()
    m["nodes"][0]["key"] = True
    write_map(unit, m)
    items = legend_of(unit)
    assert [e["text"] for e in items if e["type"] == "text"] == [*english, "key idea"]
    shapes = [e for e in items if e["type"] != "text"]
    assert [style(e) for e in shapes] == [
        KIND_STYLES["definition"], KIND_STYLES["example"], ("rectangle", 2, "solid", None)]
    assert shapes[-1]["backgroundColor"] == load_palette()["highlight"]
    assert all(e["backgroundColor"] == "transparent" for e in shapes[:-1])
    assert all(e["boundElements"] == [] for e in shapes)
    texts = [e for e in items if e["type"] == "text"]
    assert all((e["textAlign"], e["verticalAlign"], e["containerId"], e["fontSize"]) == ("left", "top", None, 16)
               for e in texts)
    for sample, text in zip(shapes, texts):
        assert (sample["width"], sample["height"]) == (48, 32)
        assert text["x"] == approx(right(sample) + 12) and text["y"] == approx(sample["y"] + 6)
    for text, sample in zip(texts, shapes[1:]):
        assert sample["x"] == approx(right(text) + 40)
    scene = read_scene(unit / "map.excalidraw")
    lowest = max(bottom(e) for e in node_shapes(scene))
    assert all(e["y"] == approx(lowest + 90) for e in shapes)
    leftmost = min([e["x"] for e in node_shapes(scene)]
                   + [a["x"] + px for a in arrows(scene) for px, _ in a["points"]])
    assert shapes[0]["x"] == approx(leftmost)


def test_legend_names_every_kind_once():
    m = {"nodes": [node(kind[:3] + twice, kind) for twice in "ab" for kind in reversed(KIND_STYLES)], "edges": []}

    def names(language):
        return [e["text"] for e in legend(build_scene(m, language=language)) if e["type"] == "text"]

    assert names("en") == ["definition", "theorem or result", "method", "example", "pitfall", "question"]
    assert names("zh") == ["定义", "定理或结论", "方法", "例子", "易错点", "问题"]
    assert names("pt-BR") == ["definição", "teorema ou resultado", "método", "exemplo", "erro comum",
                              "pergunta"]
    shapes = [e for e in legend(build_scene(m)) if e["type"] != "text"]
    assert [style(e) for e in shapes] == list(KIND_STYLES.values())


def test_legend_stands_clear_of_the_arrows():
    m = {"nodes": [node(i, order=n) for n, i in enumerate("pqr", 1)],
         "edges": [edge("p", "q"), edge("p", "r", "leads to")]}
    scene = build_scene(m)
    lane = min(a["x"] + x for a in arrows(scene) for x, _ in a["points"])
    assert lane < min(s["x"] for s in node_shapes(scene))
    assert legend(scene)[0]["x"] == approx(lane)


def test_a_view_without_nodes_has_no_legend():
    m = {"nodes": [node("a")], "edges": [], "views": [{"id": "v", "nodes": []}]}
    assert build_scene(m, "v")["elements"] == []


def test_malformed_plan_ends_in_one_line(tmp_path, capsys):
    unit = unit_at(tmp_path)
    write_map(unit, map_with_edge("uses"))
    (unit / "plan.json").write_text("{", encoding="utf-8", newline="\n")
    capsys.readouterr()
    assert main(render_argv(unit)) == 1
    captured = capsys.readouterr()
    assert captured.out == "" and captured.err.startswith("plan.json") and captured.err.count("\n") == 1
    assert list(unit.glob("*.excalidraw*")) == []


def test_drawing_is_deterministic(tmp_path):
    m = map_with_views()
    m["nodes"][1]["key"] = True
    del m["views"]
    first, second = unit_at(tmp_path, 1), unit_at(tmp_path, 2)
    for unit in (first, second):
        write_map(unit, m)
        assert main(render_argv(unit)) == 0
    data = (first / "map.excalidraw").read_bytes()
    assert data == (second / "map.excalidraw").read_bytes()
    assert data.decode("utf-8") == json.dumps(json.loads(data), ensure_ascii=False, indent=2) + "\n"


def test_obsidian_form_wraps_the_same_scene(tmp_path):
    m = map_with_views()
    del m["views"]
    m["nodes"][1]["label"] = "实际年利率"
    plain, vault = unit_at(tmp_path, 1), unit_at(tmp_path, 2)
    write_map(plain, m)
    write_map(vault, m)
    assert main(render_argv(plain)) == 0
    assert main(render_argv(vault, "--obsidian")) == 0
    assert (vault / "map.excalidraw.md").exists() and not (vault / "map.excalidraw").exists()
    text = (vault / "map.excalidraw.md").read_text(encoding="utf-8")
    assert text.startswith("---\n\nexcalidraw-plugin: parsed\ntags: [excalidraw]\n\n---\n")
    assert text.endswith("%%\n")
    scene = read_scene(plain / "map.excalidraw")
    texts = [e for e in scene["elements"] if e["type"] == "text"]
    listing = "".join(f"{e['originalText']} ^{e['id']}\n\n" for e in texts)
    assert text.split("## Text Elements\n", 1)[1].startswith(listing)
    body = text.split("```json\n", 1)[1].split("\n```\n%%", 1)[0]
    assert json.loads(body) == scene


def test_cli_map_render_writes_one_file_per_view(tmp_path, capsys):
    unit = unit_at(tmp_path)
    write_map(unit, map_with_views())
    capsys.readouterr()
    assert main(render_argv(unit)) == 0
    expected = [unit / "map-a.excalidraw", unit / "map-b.excalidraw"]
    out = json.loads(capsys.readouterr().out)
    assert out == {"paths": [str(p) for p in expected]}
    assert all(p.is_absolute() and p.is_file() for p in expected)
    assert sorted(s["customData"]["node"] for s in node_shapes(read_scene(expected[1]))) == ["b", "c"]
    assert not (unit / "map.excalidraw").exists()
    assert main(render_argv(unit, "--view", "a")) == 0
    assert json.loads(capsys.readouterr().out) == {"path": str(unit / "map.excalidraw")}
    plain = unit_at(tmp_path, 2)
    write_map(plain, map_with_edge("uses"))
    assert main(render_argv(plain)) == 0
    assert json.loads(capsys.readouterr().out) == {"path": str(plain / "map.excalidraw")}
    assert sorted(p.name for p in plain.glob("*.excalidraw*")) == ["map.excalidraw"]


def test_cli_map_render_unknown_view_exits_2(tmp_path, capsys):
    unit = unit_at(tmp_path)
    write_map(unit, map_with_views())
    capsys.readouterr()
    assert main(render_argv(unit, "--view", "nope")) == 2
    captured = capsys.readouterr()
    assert captured.out == "" and captured.err == "unknown view: nope\n"
    assert list(unit.glob("*.excalidraw*")) == []


def test_cli_map_render_view_id_must_be_a_file_name(tmp_path, capsys):
    unit = unit_at(tmp_path)
    m = map_with_views()
    m["views"].append({"id": "a/b", "nodes": ["a"]})
    write_map(unit, m)
    capsys.readouterr()
    assert main(render_argv(unit)) == 1
    render = capsys.readouterr()
    assert main(["map", "mermaid", "--unit", str(unit)]) == 1
    assert render.err == capsys.readouterr().err and "a/b" in render.err and render.err.count("\n") == 1
    assert list(unit.glob("*.excalidraw*")) == []


def test_cli_map_render_keeps_an_edited_drawing(tmp_path, capsys):
    unit = unit_at(tmp_path)
    write_map(unit, map_with_views())
    assert main(render_argv(unit)) == 0
    edited = unit / "map-b.excalidraw"
    edited.write_text("{}\n", encoding="utf-8", newline="\n")
    (unit / "map-a.excalidraw").unlink()
    capsys.readouterr()
    assert main(render_argv(unit)) == 3
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == f"{edited} already exists; rerun with --force to replace it\n"
    assert edited.read_bytes() == b"{}\n"
    assert not (unit / "map-a.excalidraw").exists()  # every target is checked before the first write
    assert main(render_argv(unit, "--force")) == 0
    assert read_scene(edited)["type"] == "excalidraw"


# ---- the picture (P1 to P5) ------------------------------------------------------------


BROWSER = "/opt/a browser/chrome"
NO_PNG_HINT = ", or rerun with --no-png for the editable file alone\n"
NOT_DRAWN_HINT = "; rerun with --no-png for the editable file alone\n"
LIBRARY = {
    "https://files.example.com/react@1.0.0/react.js": b"// react\n",
    "https://files.example.com/react-dom@1.0.0/react-dom.js": b"// react-dom\n",
    "https://files.example.com/excalidraw@1.0.0/excalidraw.js": b"// excalidraw\n",
}


def png_argv(unit, *extra):
    return ["map", "render", "--unit", str(unit), *extra]


def must_not_run(*args, **kwargs):
    raise AssertionError("must not be called")


def drawings(unit):
    return sorted(p.name for p in unit.iterdir() if p.name != "map.json")


def tiny_png():
    buffer = io.BytesIO()
    Image.new("L", (4, 4), 128).save(buffer, "PNG")
    return buffer.getvalue()


def dom_of(status, png=b""):
    data = f"data:image/png;base64,{base64.b64encode(png).decode('ascii')}" if png else ""
    return (f'<html><body><pre id="status">{html.escape(status)}</pre><pre id="png">{data}</pre>'
            '<script id="scene" type="application/json">{}</script></body></html>\n')


class FakeBrowser:
    """A stand-in for ``headless.run``: keeps each argv and the page it names, and answers with one DOM."""

    def __init__(self, answer):
        self.answer = answer
        self.argvs, self.pages, self.folders = [], [], []

    def __call__(self, argv, timeout=60.0):
        page = Path(urllib.request.url2pathname(urllib.parse.urlparse(argv[-1]).path))
        profile = Path(next(a for a in argv if a.startswith("--user-data-dir=")).split("=", 1)[1])
        assert page.name == "page.html" and profile.is_dir()
        self.argvs.append(argv)
        self.pages.append(page.read_text(encoding="utf-8"))
        self.folders += [page.parent, profile]
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


@pytest.fixture
def machine(tmp_path, monkeypatch):
    """A machine with a browser and a library to fetch: ``machine(answer)`` sets what the browser answers."""
    base = tmp_path / "配置" / "课程 资料"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(base))
    monkeypatch.setenv("APPDATA", str(base))
    manifest = [
        render_assets.Asset(name=name, file=f"{name}.js", url=url, sha256=hashlib.sha256(body).hexdigest(),
                            licence="MIT", project=name)
        for name, (url, body) in zip(["react", "react-dom", "excalidraw"], LIBRARY.items())
    ]
    monkeypatch.setattr(render_assets, "load_manifest", lambda path=None: manifest)
    monkeypatch.setattr(render_assets, "download", LIBRARY.__getitem__)
    monkeypatch.setattr(headless, "find_browser", lambda: BROWSER)

    def answers(answer):
        fake = FakeBrowser(answer)
        monkeypatch.setattr(headless, "run", fake)
        return fake

    return answers


def test_map_render_without_a_browser_exits_3(tmp_path, tmp_cfg, monkeypatch, capsys):
    monkeypatch.setattr(headless, "find_browser", lambda: None)
    monkeypatch.setattr(render_assets, "download", must_not_run)
    unit = unit_at(tmp_path)
    write_map(unit, map_with_views())
    capsys.readouterr()
    assert main(png_argv(unit)) == 3
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == (
        "map render: no Chromium-family browser found; install Chrome, Chromium or Edge, or set CHROME_PATH to one, "
        "or rerun with --no-png for the editable file alone\n"
    )
    assert drawings(unit) == []


def test_map_render_offline_without_the_library_exits_3(tmp_path, tmp_cfg, monkeypatch, capsys):
    def offline(url):
        raise OSError("no network")

    monkeypatch.setattr(headless, "find_browser", lambda: BROWSER)
    monkeypatch.setattr(headless, "run", must_not_run)
    monkeypatch.setattr(render_assets, "download", offline)
    unit = unit_at(tmp_path)
    write_map(unit, map_with_views())
    capsys.readouterr()
    assert main(png_argv(unit)) == 3
    captured = capsys.readouterr()
    assert captured.out == "" and captured.err.count("\n") == 1
    assert captured.err.startswith("map render: react-18.3.1.production.min.js is not cached")
    assert captured.err.endswith(NO_PNG_HINT)
    assert drawings(unit) == []


def test_map_render_draws_png_through_the_browser_function(tmp_path, machine, capsys):
    picture = tiny_png()
    browser = machine(dom_of("done 4x4", picture))
    unit = unit_at(tmp_path)
    m = map_with_edge("uses")
    m["nodes"][0]["label"] = "</script><b>x"
    m["nodes"][1]["label"] = "<!--<script>"
    write_map(unit, m)
    capsys.readouterr()
    assert main(png_argv(unit)) == 0
    editable, png = unit / "map.excalidraw", unit / "map.png"
    assert json.loads(capsys.readouterr().out) == {"paths": [str(editable), str(png)]}
    assert png.read_bytes() == picture
    # P2: the page
    [page] = browser.pages
    cached = [render_assets.cache_dir() / f"{name}.js" for name in ("react", "react-dom", "excalidraw")]
    assert all(path.is_file() for path in cached)
    assert re.findall(r'<script src="([^"]*)"></script>', page) == [path.as_uri() for path in cached]
    assert r"<\/script><b>x" in page and r"\u003c!--<script>" in page
    assert "</script><b>x" not in page and "<!--<script>" not in page
    embedded = page.split('<script id="scene" type="application/json">', 1)[1].split("</script>", 1)[0]
    assert json.loads(embedded) == read_scene(editable)
    # P3: the browser's argv, and nothing left behind
    [argv] = browser.argvs
    page_folder, profile = browser.folders
    page_uri = (page_folder / "page.html").as_uri()
    assert argv == headless.chrome_argv(BROWSER, profile, page_uri, "--dump-dom")
    assert argv[0] == BROWSER and argv[-2:] == ["--dump-dom", page_uri]
    assert "--headless=new" in argv and "--host-resolver-rules=MAP * ~NOTFOUND" in argv
    assert not page_folder.exists() and not profile.exists()
    # P4: a kept PNG ends the command before anything is written
    editable.unlink()
    assert main(png_argv(unit)) == 3
    assert capsys.readouterr().err == f"{png} already exists; rerun with --force to replace it\n"
    assert not editable.exists() and png.read_bytes() == picture
    assert len(browser.argvs) == 1
    png.write_bytes(b"old")
    assert main(png_argv(unit, "--force")) == 0
    assert editable.is_file() and png.read_bytes() == picture


def test_map_render_writes_a_png_beside_each_view(tmp_path, machine, capsys):
    browser = machine(dom_of("done 4x4", tiny_png()))
    unit = unit_at(tmp_path)
    write_map(unit, map_with_views())
    capsys.readouterr()
    assert main(png_argv(unit, "--obsidian")) == 0
    names = ["map-a.excalidraw.md", "map-a.png", "map-b.excalidraw.md", "map-b.png"]
    assert json.loads(capsys.readouterr().out) == {"paths": [str(unit / name) for name in names]}
    assert drawings(unit) == names
    assert len(set(browser.folders)) == 4  # a fresh page folder and profile for each picture
    assert main(png_argv(unit, "--view", "b")) == 0
    assert json.loads(capsys.readouterr().out) == {"paths": [str(unit / "map.excalidraw"), str(unit / "map.png")]}


@pytest.mark.parametrize("answer, reason", [
    (dom_of("error: boom"), "boom"),
    (dom_of("error: a < b"), "a < b"),
    (dom_of("running"), "the page did not finish"),
    ("", "the page did not finish"),
    (dom_of("done 4x4"), "the page gave no PNG"),
    (dom_of("done 4x4", b"not a picture"), "the page gave no PNG"),
    (headless.HeadlessFailed("the browser did not finish within 60 s"), "the browser did not finish within 60 s"),
], ids=["error", "entities", "running", "empty", "no-png", "not-png", "headless"])
def test_a_page_error_is_one_line_and_writes_nothing(tmp_path, machine, capsys, answer, reason):
    browser = machine(answer)
    unit = unit_at(tmp_path)
    write_map(unit, map_with_edge("uses"))
    capsys.readouterr()
    assert main(png_argv(unit)) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == f"map render: the browser could not draw map.png: {reason}{NOT_DRAWN_HINT}"
    assert drawings(unit) == []
    assert len(browser.folders) == 2 and not any(folder.exists() for folder in browser.folders)


def test_every_png_is_drawn_before_the_first_file_is_written(tmp_path, machine, monkeypatch, capsys):
    unit = unit_at(tmp_path)
    write_map(unit, map_with_views())
    answers = [dom_of("done 4x4", tiny_png()), dom_of("error: boom")]
    machine("")
    monkeypatch.setattr(headless, "run", lambda argv, timeout=60.0: answers.pop(0))
    capsys.readouterr()
    assert main(png_argv(unit)) == 1
    assert capsys.readouterr().err == f"map render: the browser could not draw map-b.png: boom{NOT_DRAWN_HINT}"
    assert drawings(unit) == []


def test_no_png_needs_neither_browser_nor_library(tmp_path, tmp_cfg, monkeypatch, capsys):
    monkeypatch.setattr(headless, "find_browser", must_not_run)
    monkeypatch.setattr(render_assets, "download", must_not_run)
    unit = unit_at(tmp_path)
    write_map(unit, map_with_edge("uses"))
    capsys.readouterr()
    assert main(png_argv(unit, "--no-png")) == 0
    assert json.loads(capsys.readouterr().out) == {"path": str(unit / "map.excalidraw")}
    assert drawings(unit) == ["map.excalidraw"]


def test_a_target_that_cannot_be_written_is_one_line(tmp_path, capsys):
    unit = unit_at(tmp_path)
    write_map(unit, map_with_edge("uses"))
    (unit / "map.excalidraw").mkdir()
    capsys.readouterr()
    assert main(png_argv(unit, "--no-png", "--force")) == 1
    captured = capsys.readouterr()
    assert captured.out == "" and len(captured.err.splitlines()) == 1
    assert "map.excalidraw" in captured.err


# ---- one real render (P6) ----------------------------------------------------------------


def test_real_browser_draws_a_map(tmp_path, monkeypatch, capsys):
    """The learner's own configuration folder and browser; runs wherever both the browser and the library exist."""
    library = [a for a in render_assets.load_manifest() if a.name in ("react", "react-dom", "excalidraw")]
    assert len(library) == 3
    needs_to_draw(library)
    monkeypatch.setattr(render_assets, "download", must_not_run)
    unit = unit_at(tmp_path)
    write_map(unit, {
        "nodes": [node("a", "definition", "实际年利率", order=1), node("b", "theorem", order=2, key=True),
                  node("c", "method"), node("d", "example"), node("e", "pitfall"),
                  node("f", "question")],
        "edges": [edge("a", "b", "gives"), edge("c", "b"), edge("d", "a", "例如")],
    })
    capsys.readouterr()
    code = main(png_argv(unit))
    captured = capsys.readouterr()
    assert (code, captured.err) == (0, "")
    with Image.open(unit / "map.png") as image:
        assert image.format == "PNG"
        assert min(image.size) > 200
        low, high = image.convert("L").getextrema()
    assert low != high


# ---- D1: the documents ---------------------------------------------------------------


def test_documents_describe_map_render():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    skill = root / "skills" / "tutor-any-lecture"

    def read(*parts):
        return skill.joinpath(*parts).read_text(encoding="utf-8")

    text = read("SKILL.md")
    assert "`tutor-any-lecture map render --unit DIR`" in text
    assert "--obsidian" in text and "and the drawings of map render" in text
    assert "excalidraw-concept-map" not in text
    text = read("references", "teaching.md")
    assert '"key"?' in text and "map-<view>.excalidraw" in text and "--force" in text
    assert "theorem or result" in text and "the kinds that occur" in text
    text = read("references", "gate.md")
    assert "an `order` used twice" in text
    (row,) = [line for line in text.split("\n") if line.startswith("| `map` |")]
    assert "letter case" in row
    assert "for `map mermaid` or `map render`" in read("references", "commands.md")
    assert "map-<view>.excalidraw" in read("references", "output-targets", "markdown.md")
    assert "tutor-any-lecture map render --unit DIR --obsidian" in read("references", "output-targets", "obsidian.md")
    changelog = (root / "CHANGELOG.md").read_text(encoding="utf-8")
    newest = changelog.split("\n## ", 2)[1]
    assert "editable Excalidraw drawings" in newest


def test_documents_describe_the_png():
    root = Path(__file__).resolve().parents[1]
    skill = root / "skills" / "tutor-any-lecture"
    expected = {
        "SKILL.md": ["--no-png", "Chromium-family browser"],
        "references/teaching.md": ["map-<view>.png", "SHA-256", "render-assets", "image export"],
        "references/commands.md": ["rerun with `--no-png`", "each view's editable file then its PNG"],
        "references/output-targets/markdown.md": ["map-<view>.png"],
        "references/output-targets/obsidian.md": ["and its `.png` when one was written"],
        "references/agents/generic.md": ["tutor-any-lecture map render --unit DIR --no-png"],
    }
    missing = [(name, phrase) for name, phrases in expected.items() for phrase in phrases
               if phrase not in (skill / name).read_text(encoding="utf-8")]
    assert missing == []
    changelog = (root / "CHANGELOG.md").read_text(encoding="utf-8")
    assert "a PNG of each" in changelog.split("\n## ", 2)[1]
