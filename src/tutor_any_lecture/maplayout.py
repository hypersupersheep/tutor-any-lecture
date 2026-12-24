"""Where everything on a drawn concept map stands: text, boxes, and the arrows between them.

``layout`` takes the nodes and edges of one view and returns the boxes in the order of their
numbers and the arrows in the order of map.json. It knows nothing of Excalidraw's elements:
``drawing`` turns the result into a scene. The same map gives the same layout in every run and
on every system: no set is walked through where the order matters, and what decides between two
choices is a whole number or is rounded.

**The tree.** The main line (the nodes with ``order``) runs down column 0. Every other node hangs
on the first node that reaches it, breadth first from the whole main line at once, and stands in
the column after that node's. What hangs on a node is stacked and centred on it.
"""

from __future__ import annotations

import math
import unicodedata
from dataclasses import dataclass, field

LABEL_SIZE, LABEL_LIMIT = 20, 220
VERB_SIZE, VERB_LIMIT = 16, 160
LINE_HEIGHT = 1.25
TEXT_AIR = 2    # added to the measured width of a text
VERB_AIR = 12   # the same for a verb: its arrow is interrupted by this much more than the word, both sides together

BOX_PAD_X, BOX_PAD_Y, BOX_MIN_W = 40, 30, 120
ELLIPSE_W, ELLIPSE_H = 1.3, 1.42  # an ellipse against the box its text needs

GAP = 6            # an arrow stops this far from a box; also its binding gap
TAIL_FREE = 16     # line that stays free between an arrow's tail and its verb
HEAD_FREE = 34     # line that stays free between a verb and the arrow's end, arrowhead included
VERB_FREE = 28     # line that stays free on either side of the verb of a straight arrow

ROW_GAP = 90       # the least gap between two main nodes, and above the nodes without any link
SIBLING_GAP = 36   # the least gap between two children of one node
STACK_GAP = 56     # between the children of one main node and those of the next that has any
COLUMN_GAP = 150   # the least gap before a column
LOOSE_PER_ROW, LOOSE_GAP = 3, 60  # nodes without any link stand in rows

PORT_STEP = 19     # between two arrows on one side of a box
PORTS_PAD = 20     # a box with many children is this much higher than the steps between its arrows
LANE_FIRST, LANE_STEP = 24, 16    # from a column to the first lane behind it, and between two lanes

# A character's width in Helvetica, in em; Arial and Liberation Sans have the same widths.
WIDTHS = {
    0.222: "ijl",
    0.278: " !,./:;I[\\]ft|'",
    0.333: "()-r`{}",
    0.389: "*\"",
    0.5: "Jcksvxyz",
    0.556: "#$0123456789?L_abdeghnopqu–",
    0.584: "+<=>~",
    0.611: "FTZ",
    0.667: "&ABEKPSVXY",
    0.722: "CDHNRUw",
    0.778: "GOQ",
    0.833: "Mm",
    0.889: "%",
    0.944: "W",
    1.015: "@",
}
EM = 1000           # the width of a wide character, in thousandths of an em
OTHER_WIDTH = 600   # that of a character which is neither wide nor in the table
_THOUSANDTHS = {ch: round(em * EM) for em, chars in WIDTHS.items() for ch in chars}


# ---- text ------------------------------------------------------------------------


def _wide(ch: str) -> bool:
    return unicodedata.east_asian_width(ch) in ("W", "F")


def _thousandths(text: str) -> int:
    """The width of one line in thousandths of an em: a whole number, so that a tie is a tie everywhere."""
    return sum(EM if _wide(ch) else _THOUSANDTHS.get(ch, OTHER_WIDTH) for ch in text)


def text_width(text: str, size: float) -> float:
    """The width of one line in Helvetica; a wide or fullwidth character counts ``size``."""
    return _thousandths(text) * size / EM


def _pieces(text: str) -> list[tuple[str, str]]:
    """The runs between break points, each with what precedes it: " " (a dropped space) or ""."""
    runs: list[tuple[str, str]] = []
    run, before = "", ""
    for ch in " ".join(text.split()):
        if ch == " ":
            runs.append((before, run))
            run, before = "", " "
        elif run and (_wide(ch) or _wide(run[-1])):
            # Either side wide: a line may break between the two characters.
            runs.append((before, run))
            run, before = ch, ""
        else:
            run += ch
    if run:
        runs.append((before, run))
    return runs


def _cut(run: str, limit: float, size: float) -> list[str]:
    """A run in pieces no wider than ``limit``, each as wide as fits.

    A last piece of one or two characters takes some of the piece before it until it holds three, if three fit."""
    pieces = [run[:1]]
    for ch in run[1:]:
        if text_width(pieces[-1] + ch, size) > limit:
            pieces.append("")
        pieces[-1] += ch
    if len(pieces) > 1 and len(pieces[-1]) < 3 and text_width(run[-3:], size) <= limit:
        moved = 3 - len(pieces[-1])
        pieces[-2:] = [pieces[-2][:-moved], run[-3:]]
    return pieces


def _balance(lines: tuple[tuple[str, int], ...]) -> tuple:
    """The sort key of one way to break a text, lines with their widths: the least one is the best.

    The fewest lines; then a last line of more than two characters; then the narrowest widest line, the
    narrowest second widest, and so on; then the longer lines first."""
    widths = [width for _, width in lines]
    stray = len(lines[-1][0].replace(" ", "")) <= 2
    return len(lines), stray, sorted(widths, reverse=True), [-width for width in widths]


def wrap(text: str, limit: float, size: float) -> list[str]:
    """Balanced lines no wider than ``limit`` (see ``text_width``), breaking at spaces and next to wide characters.

    Whitespace runs collapse to one space. ``_balance`` says which breaks are chosen. A run without a
    break point that is wider than ``limit`` is cut between characters first (``_cut``), and its pieces
    are then runs like any other. There is no dictionary, so a Chinese word may be split.
    """
    runs = [(before if k == 0 else "", piece)
            for before, run in _pieces(text) for k, piece in enumerate(_cut(run, limit, size))]
    # best[i] is the best way to break what starts at run i. Whatever the first line is, the best rest
    # after it makes the best whole, so one result for each start is enough.
    best: list[tuple[tuple[str, int], ...]] = [()] * (len(runs) + 1)
    for start in reversed(range(len(runs))):
        choices = []
        line = ""
        for end in range(start, len(runs)):
            before, run = runs[end]
            line = line + before + run if line else run
            if end > start and text_width(line, size) > limit:
                break
            choices.append(((line, _thousandths(line)), *best[end + 1]))
        best[start] = min(choices, key=_balance)
    return [line for line, _ in best[0]]


class Text:
    """A text wrapped to its limit and measured; with ``limit`` None it stays on one line."""

    def __init__(self, original: str, size: float, limit: float | None, air: int = TEXT_AIR) -> None:
        self.original = original
        self.size = size
        self.lines = (wrap(original, limit, size) if limit is not None else [original]) or [""]
        self.width = math.ceil(max(text_width(line, size) for line in self.lines)) + air
        self.height = len(self.lines) * size * LINE_HEIGHT


# ---- boxes ------------------------------------------------------------------------


class Box:
    """One node: its text, its size, its place, and its part in the tree."""

    def __init__(self, node: dict, position: int) -> None:
        self.node = node
        self.id: str = node["id"]
        self.position = position  # in map.json
        self.ellipse = node["type"] == "example"
        label = node["label"]
        if "order" in node:
            label = f"({node['order']}) {label}"
        self.text = Text(label, LABEL_SIZE, LABEL_LIMIT)
        self.w = max(self.text.width + BOX_PAD_X, BOX_MIN_W)
        self.h = self.text.height + BOX_PAD_Y
        if self.ellipse:
            self.w, self.h = round(self.w * ELLIPSE_W), round(self.h * ELLIPSE_H)
        self.x = self.y = 0.0

        self.column = 0
        self.children: list[Box] = []
        self.link: _Link | None = None  # the link that hangs this box on its parent
        self.gaps: list[float] = []     # between each child and the next
        self.stack = 0.0                # the height of everything that hangs on this box
        self.span = 0.0                 # the height of the box and of what hangs on it, whichever is more

    @property
    def cx(self) -> float:
        return self.x + self.w / 2

    @property
    def cy(self) -> float:
        return self.y + self.h / 2

    def reach(self, dx: float, dy: float) -> float:
        """How far the outline lies from the centre along the unit direction (dx, dy)."""
        a, b = self.w / 2, self.h / 2
        if self.ellipse:
            return 1 / math.hypot(dx / a, dy / b)
        return min(a / abs(dx) if dx else math.inf, b / abs(dy) if dy else math.inf)


# ---- the tree ---------------------------------------------------------------------


class _Link:
    """An edge between two different nodes, with its verb."""

    def __init__(self, edge: dict) -> None:
        self.edge = edge
        self.source: str = edge["from"]
        self.target: str = edge["to"]
        self.ends = frozenset((self.source, self.target))
        self.verb = Text(edge["verb"], VERB_SIZE, VERB_LIMIT, VERB_AIR)


@dataclass
class _Tree:
    """The boxes of a view and how they hang together."""

    boxes: dict[str, Box]  # by node id, in map.json's order
    main: list[Box]        # the main line, or the one box that stands for it
    heads: list[Box] = field(default_factory=list)  # column 0 from top to bottom: the main line, then other pieces
    loose: list[Box] = field(default_factory=list)  # nodes without any link that are not on the main line

    @property
    def hanging(self) -> list[Box]:
        """The boxes that stand in the columns: all but the loose ones."""
        return [box for box in self.boxes.values() if box not in self.loose]


def _grow(heads: list[Box], boxes: dict[str, Box], links: list[_Link], seen: set[str]) -> None:
    """Hang each node that ``heads`` reach, breadth first, on the first box that reaches it."""
    queue = list(heads)
    for box in queue:  # the queue grows as it is walked through
        for link in links:
            if box.id not in link.ends:
                continue
            other = link.target if link.source == box.id else link.source
            if other in seen:
                continue
            seen.add(other)
            child = boxes[other]
            child.column = box.column + 1
            child.link = link
            box.children.append(child)
            queue.append(child)


def _tree(nodes: list[dict], links: list[_Link]) -> _Tree:
    """The boxes of a view, each one hung on its parent."""
    boxes = {node["id"]: Box(node, n) for n, node in enumerate(nodes)}
    degree = {node_id: sum(node_id in link.ends for link in links) for node_id in boxes}
    loose = [box for box in boxes.values() if degree[box.id] == 0 and "order" not in box.node]
    main = sorted((box for box in boxes.values() if "order" in box.node), key=lambda box: box.node["order"])
    if not main and links:  # no main line: the node with the most links heads the map
        main = [max(boxes.values(), key=lambda box: (degree[box.id], -box.position))]
    tree = _Tree(boxes, main, list(main), loose)
    seen = {box.id for box in main}
    _grow(main, boxes, links, seen)
    for box in tree.hanging:  # a piece that no main node reaches gets a row of its own, headed by its first node
        if box.id not in seen:
            seen.add(box.id)
            tree.heads.append(box)
            _grow([box], boxes, links, seen)
    return tree


# ---- places -----------------------------------------------------------------------

_Heights = dict[frozenset[str], float]  # two linked nodes -> the height of the verb between them


@dataclass
class _Columns:
    """The columns, by number: where the boxes of each start, and the room before each."""

    left: list[float]
    gap: list[float]


def _verb_heights(links: list[_Link]) -> _Heights:
    """The height of the verb between two linked nodes; of two links, that of the higher verb."""
    heights: _Heights = {}
    for link in links:
        heights[link.ends] = max(heights.get(link.ends, 0), link.verb.height)
    return heights


def _gap_below(above: Box, below: Box, least: float, heights: _Heights) -> float:
    """The gap between two boxes that stand one below the other: ``least``, or what the verb between them needs."""
    height = heights.get(frozenset((above.id, below.id)))
    return least if height is None else max(least, 2 * (GAP + VERB_FREE) + height)


def _stacked(children: list[Box], heights: _Heights) -> list[Box]:
    """The children from top to bottom: in their order, but one with a link to the last one follows it."""
    waiting, ordered = list(children), []
    while waiting:
        following = waiting[0]
        if ordered:
            linked = (box for box in waiting if frozenset((ordered[-1].id, box.id)) in heights)
            following = next(linked, following)
        waiting.remove(following)
        ordered.append(following)
    return ordered


def _measure(box: Box, heights: _Heights) -> None:
    """Order the children of ``box``, and work out how much height it needs with everything that hangs on it."""
    box.children = _stacked(box.children, heights)
    ports = len(box.children) // 2  # the arrows that leave above the middle of the side, and as many below it
    if ports > 1:
        box.h = max(box.h, 2 * PORT_STEP * ports + PORTS_PAD)
    for child in box.children:
        _measure(child, heights)
    box.gaps = [_gap_below(above, below, SIBLING_GAP, heights)
                for above, below in zip(box.children, box.children[1:])]
    box.stack = sum(child.span for child in box.children) + sum(box.gaps)
    box.span = max(box.h, box.stack)


def _lay_columns(hanging: list[Box]) -> _Columns:
    """Give every box its x. Each column is as wide as its widest box needs, and the room before it holds the
    lanes and the longest verb of the arrows that enter it."""
    count = 1 + max((box.column for box in hanging), default=0)
    width = [max((box.w for box in hanging if box.column == c), default=0) for c in range(count)]
    gap = [0] + [COLUMN_GAP] * (count - 1)
    for box in hanging:
        if box.children:
            lanes = (len(box.children) + 1) // 2
            verb = max(child.link.verb.width for child in box.children)
            room = 2 * GAP + LANE_FIRST + LANE_STEP * (lanes - 1) + TAIL_FREE + verb + HEAD_FREE
            gap[box.column + 1] = max(gap[box.column + 1], room)
    left = [sum(width[:c]) + sum(gap[:c + 1]) for c in range(count)]
    for box in hanging:
        box.x = left[box.column] if box.column else (width[0] - box.w) / 2
    return _Columns(left, gap)


def _stand(box: Box, middle: float) -> None:
    """Put ``box`` at the height ``middle``, and what hangs on it around the same height."""
    box.y = middle - box.h / 2
    top = middle - box.stack / 2
    for child, gap in zip(box.children, [*box.gaps, 0]):
        _stand(child, top + child.span / 2)
        top += child.span + gap


def _stand_heads(heads: list[Box], heights: _Heights) -> None:
    """Run the heads down column 0, the children of each clear of those of the heads above it."""
    top = stack_top = 0.0
    for head, below in zip(heads, [*heads[1:], None]):
        _measure(head, heights)
        middle = top + head.h / 2
        if head.children:
            middle = max(middle, stack_top + head.span / 2)
            stack_top = middle + head.span / 2 + STACK_GAP
        _stand(head, middle)
        if below is not None:
            top = middle + head.h / 2 + _gap_below(head, below, ROW_GAP, heights)


def _stand_loose(loose: list[Box], top: float) -> None:
    """Set the nodes without any link in rows from ``top`` down, each box centred on its row's middle."""
    for start in range(0, len(loose), LOOSE_PER_ROW):
        row = loose[start:start + LOOSE_PER_ROW]
        height = max(box.h for box in row)
        x = 0.0
        for box in row:
            box.x, box.y = x, top + (height - box.h) / 2
            x += box.w + LOOSE_GAP
        top += height + LOOSE_GAP


def _place(tree: _Tree, links: list[_Link]) -> _Columns:
    """Give every box its place."""
    columns = _lay_columns(tree.hanging)
    _stand_heads(tree.heads, _verb_heights(links))
    _stand_loose(tree.loose, max((box.y + box.h + ROW_GAP for box in tree.hanging), default=0.0))
    return columns


def layout(nodes: list[dict], edges: list[dict]) -> list[Box]:
    """The boxes of one view in the order of their numbers: column by column, each from top to bottom."""
    links = [_Link(edge) for edge in edges if edge["from"] != edge["to"]]
    tree = _tree(nodes, links)
    _place(tree, links)
    return sorted(tree.boxes.values(), key=lambda box: (box.column, box.y))
