"""Where everything on a drawn concept map stands: text, boxes, and the arrows between them.

``layout`` takes the nodes and edges of one view and returns the boxes in the order of their
numbers and the arrows in the order of map.json. It knows nothing of Excalidraw's elements:
``drawing`` turns the result into a scene. The same map gives the same layout in every run and
on every system: no set is walked through where the order matters, and what decides between two
choices is a whole number or is rounded.

**The tree.** The main line (the nodes with ``order``) runs down column 0. Every other node hangs
on the first node that reaches it, breadth first from the whole main line at once, and stands in
the column after that node's. What hangs on a node is stacked and centred on it.

**The arrows.** A link of the tree leaves its parent at a place of its own, runs up or down in a
lane of its own, and enters the child at its middle, with the verb on that last run. Neighbours on
the main line are joined by a straight upright arrow. Every other link takes the cheapest of a fixed
list of routes, each tried with its verb at several places.

An arrow's verb stands on a point of the arrow, because Excalidraw puts it there again when the
learner moves something: at the middle point of an odd number of points, and in the middle of the
middle run of an even number. So a path is given the points its verb needs.
"""

from __future__ import annotations

import math
import unicodedata
from collections.abc import Iterator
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
CORNER_FREE = 8    # line that stays free between a verb and a corner of its arrow

ROW_GAP = 90       # the least gap between two main nodes, and above the nodes without any link
SIBLING_GAP = 36   # the least gap between two children of one node
STACK_GAP = 56     # between the children of one main node and those of the next that has any
COLUMN_GAP = 150   # the least gap before a column
LOOSE_PER_ROW, LOOSE_GAP = 3, 60  # nodes without any link stand in rows

PORT_STEP = 19     # between two arrows on one side of a box
PORTS_PAD = 20     # a box with many children is this much higher than the steps between its arrows
PORT_MARGIN = 16   # what stays free of arrows on the side of a low box, top and bottom together
PORT_SPARE = 0.3   # of a step: free between that margin and the outermost arrow
LANE_FIRST, LANE_STEP = 24, 16    # from a column to the first lane behind it, and between two lanes
SAME_HEIGHT = 1    # two boxes whose middles differ by no more than this are joined by a level arrow

# The routes of a link that is not part of the tree.
FACING = 0.4                      # two boxes face each other when they share this much of the smaller one's side
OVER_FIRST, OVER_STEP = 34, 30    # from two boxes to the first run over or under them, and between two such runs
OVER_TRIES = 3
SIDE_FIRST, SIDE_STEP = 60, 44    # from all boxes to the first lane left or right of them, and between two such lanes
SIDE_TRIES = 4
BEFORE_COLUMN = (16, 32)          # lanes this far before a column
BEHIND_COLUMN = 12                # a lane this far behind the widest box of the column before it
VERB_PLACES = (0.5, 0.25, 0.75)   # where on a run a verb is tried

# What a route costs. The plain part: a point for every 200 of length, and one for every point of the path.
COST_LENGTH = 200
COST_BOX = 1000         # the arrow runs through a box, or its verb lies on one
COST_VERB_ON_VERB = 500
COST_NO_LINE = 400      # a straight arrow too short for its verb
COST_LINE_ON_VERB = 300
COST_DOUBLED = 200      # two arrows lie on each other
COST_CROSSING = 12
COST_DIGITS = 6         # decimals that count: beyond them Python 3.11 and 3.12 add floats differently

# How near is too near, when a route is judged.
BOX_CLEAR_OF_LINE, BOX_CLEAR_OF_VERB = 6, 4
VERB_PAD, DRAWN_VERB_PAD = 3, 2   # around the verb that is tried, and around one that is drawn already
DOUBLED_WITHIN, DOUBLED_OVER = 7, 12  # parallel runs nearer than this, side by side for longer than that
ELLIPSE_CORE = 0.7      # of an ellipse's frame: the part an arrow of its own must not touch
CORE_INSET = 2          # a box's own arrow may touch the outline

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

Point = tuple[float, float]
Points = list[Point]
Run = tuple[Point, Point]                 # from one point of a path to the next
Rect = tuple[float, float, float, float]  # left, top, right, bottom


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

    A piece ends behind its last hyphen, slash or underscore (a name such as ``lecture-10-program-efficiency``)
    where that leaves it more than half as wide as the line.
    A last piece of one or two characters takes some of the piece before it until it holds three, if three fit."""
    pieces = [run[:1]]
    for ch in run[1:]:
        if text_width(pieces[-1] + ch, size) > limit:
            end = 1 + max(pieces[-1].rfind(mark) for mark in "-/_")
            if 2 * text_width(pieces[-1][:end], size) <= limit:
                end = len(pieces[-1])
            pieces[-1:] = [pieces[-1][:end], pieces[-1][end:]]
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

    def beside(self, y: float, right: bool) -> Point:
        """Where a level arrow at the height ``y`` ends, on the right or on the left side of the box."""
        half = self.w / 2
        if self.ellipse:
            off = min(abs(y - self.cy) / (self.h / 2), 0.95)  # near the top the outline is all but level
            half *= math.sqrt(1 - off * off)
        return (self.cx + half + GAP if right else self.cx - half - GAP), y

    def outside(self, x: float, below: bool) -> Point:
        """Where an upright arrow at ``x`` ends, below or above the box."""
        half = self.h / 2
        if self.ellipse:
            half *= math.sqrt(max(0, 1 - ((x - self.cx) / (self.w / 2)) ** 2))
        return x, (self.cy + half + GAP if below else self.cy - half - GAP)

    def rect(self, pad: float = 0) -> Rect:
        """The box's frame, moved outward by ``pad``."""
        return self.x - pad, self.y - pad, self.x + self.w + pad, self.y + self.h + pad

    def core(self) -> Rect:
        """A rectangle inside the outline that the box's own arrows must not touch."""
        part = ELLIPSE_CORE if self.ellipse else 1
        dx, dy = self.w / 2 * part - CORE_INSET, self.h / 2 * part - CORE_INSET
        return self.cx - dx, self.cy - dy, self.cx + dx, self.cy + dy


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


# ---- geometry ---------------------------------------------------------------------


def _runs(path: Points) -> list[Run]:
    """The path's runs, from each point to the next."""
    return list(zip(path, path[1:]))


def _meet(r: Rect, s: Rect) -> bool:
    return r[0] < s[2] and s[0] < r[2] and r[1] < s[3] and s[1] < r[3]


def _run_hits(a: Point, b: Point, rect: Rect) -> bool:
    """Whether the run from ``a`` to ``b`` passes through the rectangle."""
    enter, leave = 0.0, 1.0  # the part of the run that is inside, as far as is known
    for axis in (0, 1):
        low, high, step = rect[axis], rect[axis + 2], b[axis] - a[axis]
        if abs(step) < 1e-9:
            if not low < a[axis] < high:
                return False
            continue
        first, last = sorted(((low - a[axis]) / step, (high - a[axis]) / step))
        enter, leave = max(enter, first), min(leave, last)
        if enter >= leave:
            return False
    return True


def _hits(runs: list[Run], rect: Rect) -> bool:
    return any(_run_hits(a, b, rect) for a, b in runs)


def _turn(a: Point, b: Point, c: Point) -> float:
    """Positive or negative with the side of the line from ``a`` to ``b`` on which ``c`` lies."""
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _cross(a: Point, b: Point, c: Point, d: Point) -> bool:
    """Whether the run from ``a`` to ``b`` crosses that from ``c`` to ``d``."""
    return _turn(a, b, c) * _turn(a, b, d) < 0 and _turn(c, d, a) * _turn(c, d, b) < 0


def _doubled(a: Point, b: Point, c: Point, d: Point) -> bool:
    """Whether two level or two upright runs lie on each other, or nearly."""
    for across, along in ((0, 1), (1, 0)):
        parallel = abs(a[across] - b[across]) < 1 and abs(c[across] - d[across]) < 1
        if parallel and abs(a[across] - c[across]) < DOUBLED_WITHIN:
            start = max(min(a[along], b[along]), min(c[along], d[along]))
            end = min(max(a[along], b[along]), max(c[along], d[along]))
            return end - start > DOUBLED_OVER
    return False


# ---- arrows -----------------------------------------------------------------------


@dataclass
class Arrow:
    """One drawn link: its edge in map.json, its points from tail to head, and its verb."""

    edge: dict
    path: Points
    verb: Text

    def verb_rect(self, pad: float = 0) -> Rect:
        """Where Excalidraw puts the verb, moved outward by ``pad``."""
        half = len(self.path) // 2
        x, y = self.path[half]
        if len(self.path) % 2 == 0:
            before = self.path[half - 1]
            x, y = (before[0] + x) / 2, (before[1] + y) / 2
        dx, dy = self.verb.width / 2 + pad, self.verb.height / 2 + pad
        return x - dx, y - dy, x + dx, y + dy


def _straight(source: Box, target: Box) -> Points:
    """The straight line from outline to outline, along the line between the two middles."""
    dx, dy = target.cx - source.cx, target.cy - source.cy
    length = math.hypot(dx, dy) or 1
    dx, dy = dx / length, dy / length
    start = source.reach(dx, dy) + GAP
    end = target.reach(dx, dy) + GAP
    return [(source.cx + dx * start, source.cy + dy * start), (target.cx - dx * end, target.cy - dy * end)]


def _tree_paths(parent: Box, column_right: float) -> Iterator[tuple[Box, Points]]:
    """Each child of ``parent`` with the path from the parent to it; ``column_right`` ends the parent's column.

    The outermost child has the outermost place on the parent's side and the innermost lane: so the arrows of
    one parent never cross each other.
    """
    above = [child for child in parent.children if child.cy < parent.cy - SAME_HEIGHT]
    below = [child for child in parent.children if child.cy > parent.cy + SAME_HEIGHT][::-1]
    for child in parent.children:
        if child not in above and child not in below:
            yield child, [parent.beside(parent.cy, True), child.beside(child.cy, False)]
    steps = max(len(above), len(below)) + PORT_SPARE
    step = min(PORT_STEP, (parent.h - PORT_MARGIN) / 2 / steps)
    for children, sign in ((above, -1), (below, 1)):
        for n, child in enumerate(children):  # the outermost first
            start = parent.beside(parent.cy + sign * step * (len(children) - n), True)
            lane = column_right + LANE_FIRST + LANE_STEP * n
            end = child.beside(child.cy, False)
            points_at_child = child.link.target == child.id
            near, far = (TAIL_FREE, HEAD_FREE) if points_at_child else (HEAD_FREE, TAIL_FREE)
            verb_x = (lane + near + end[0] - far) / 2
            # Three points on the last run: with the first of them, the verb's, the middle one of seven.
            verb_points = [(verb_x + k, child.cy) for k in (0, 1, 2)]
            yield child, [start, (lane, start[1]), (lane, child.cy), *verb_points, end]


def _facing(source: Box, target: Box) -> Iterator[Points]:
    """An upright and a level line between two boxes that face each other."""
    left, right = max(source.x, target.x), min(source.x + source.w, target.x + target.w)
    if right - left > FACING * min(source.w, target.w):
        x, down = (left + right) / 2, target.cy > source.cy
        yield [source.outside(x, down), target.outside(x, not down)]
    top, bottom = max(source.y, target.y), min(source.y + source.h, target.y + target.h)
    if bottom - top > FACING * min(source.h, target.h):
        y, rightward = (top + bottom) / 2, target.cx > source.cx
        yield [source.beside(y, rightward), target.beside(y, not rightward)]


def _over_and_under(source: Box, target: Box) -> Iterator[Points]:
    """Out of the top of both boxes and over them, and out of the bottom and under them."""
    ends = [(source.cx + part * source.w / 5, target.cx - part * target.w / 5) for part in (0, 1, -1)]
    for n in range(OVER_TRIES):
        off = OVER_FIRST + OVER_STEP * n
        over = min(source.y, target.y) - off
        under = max(source.y + source.h, target.y + target.h) + off
        for x0, x1 in ends:
            for y, below in ((over, False), (under, True)):
                yield [source.outside(x0, below), (x0, y), (x1, y), target.outside(x1, below)]


def _lanes(source: Box, target: Box, boxes: list[Box], columns: _Columns) -> list[tuple[float, bool, bool]]:
    """The upright lanes a link may take: x, and whether the source and the target lie left of it."""
    lanes = []
    steps = [SIDE_FIRST + SIDE_STEP * n for n in range(SIDE_TRIES)]
    if source.column == target.column == 0:
        leftmost = min(box.x for box in boxes)
        lanes += [(leftmost - off, False, False) for off in steps]
    rightmost = max(box.x + box.w for box in boxes)
    lanes += [(rightmost + off, True, True) for off in steps]
    for c in range(1, len(columns.left)):
        left = columns.left[c]
        for x in (*(left - off for off in BEFORE_COLUMN), left - columns.gap[c] + BEHIND_COLUMN):
            lanes.append((x, source.column < c, target.column < c))
    return lanes


def _routes(source: Box, target: Box, boxes: list[Box], columns: _Columns) -> Iterator[Points]:
    """Every route a link outside the tree may take, the plainest first."""
    yield from _facing(source, target)
    yield _straight(source, target)
    yield from _over_and_under(source, target)
    lanes = _lanes(source, target, boxes, columns)
    for a in (0, 1, -1):  # out of the middle of the source's side, or a third of its height off it
        for b in (0, 1, -1):
            y0, y1 = source.cy + a * source.h / 3, target.cy + b * target.h / 3
            for x, source_left, target_left in lanes:
                yield [source.beside(y0, source_left), (x, y0), (x, y1), target.beside(y1, target_left)]


def _with_verb(path: Points, verb: Text) -> Iterator[Points]:
    """The path with its verb at every place tried: the verb's point becomes the middle one of an odd number.

    A path of two points stays as it is: its middle is the verb's place. On every other run the places are
    those of ``VERB_PLACES`` that leave enough line free on both sides.
    """
    if len(path) == 2:
        yield path
        return
    last = len(path) - 2
    for n, (a, b) in enumerate(_runs(path)):
        length = math.hypot(b[0] - a[0], b[1] - a[1])
        half = (verb.width if abs(a[1] - b[1]) < 1 else verb.height) / 2
        before = half + (TAIL_FREE if n == 0 else CORNER_FREE)
        after = half + (HEAD_FREE if n == last else CORNER_FREE)
        for part in VERB_PLACES:
            if part * length >= before and (1 - part) * length >= after:
                yield _with_middle(path, n, part)


def _with_middle(path: Points, n: int, part: float) -> Points:
    """The path with a point at ``part`` of its run ``n``, and with as many more beside it on that run, one point
    of the drawing apart, as make it the middle one."""
    a, b = path[n], path[n + 1]
    length = math.hypot(b[0] - a[0], b[1] - a[1])
    x, y = a[0] + (b[0] - a[0]) * part, a[1] + (b[1] - a[1]) * part
    ux, uy = (b[0] - a[0]) / length, (b[1] - a[1]) / length
    before, after = n + 1, len(path) - n - 1
    offsets = range(min(0, before - after), max(0, before - after) + 1)
    return [*path[:n + 1], *((x + ux * k, y + uy * k) for k in offsets), *path[n + 1:]]


def _cost(arrow: Arrow, ends: tuple[Box, Box], boxes: list[Box], drawn: list[tuple[Rect, list[Run]]]) -> float:
    """What is wrong with a route, against the boxes and the arrows that are drawn already: of each of these
    the verb's rectangle, moved outward by ``DRAWN_VERB_PAD``, and the runs."""
    path, runs = arrow.path, _runs(arrow.path)
    cost = sum(abs(a[0] - b[0]) + abs(a[1] - b[1]) for a, b in runs) / COST_LENGTH + len(path)
    if len(path) == 2:  # too short, and it would vanish behind its verb
        dx, dy = abs(path[1][0] - path[0][0]), abs(path[1][1] - path[0][1])
        free = (dx - arrow.verb.width if dx >= dy else dy - arrow.verb.height) / 2
        cost += COST_NO_LINE * (free < VERB_FREE)
    verb = arrow.verb_rect(VERB_PAD)
    for box in boxes:
        if box in ends:
            cost += COST_BOX * (_meet(verb, box.rect()) + _hits(runs, box.core()))
        else:
            cost += COST_BOX * (_meet(verb, box.rect(BOX_CLEAR_OF_VERB)) + _hits(runs, box.rect(BOX_CLEAR_OF_LINE)))
    for other_verb, other_runs in drawn:
        cost += COST_VERB_ON_VERB * _meet(verb, other_verb)
        cost += COST_LINE_ON_VERB * (_hits(runs, other_verb) + _hits(other_runs, verb))
        cost += COST_CROSSING * sum(_cross(*run, *other_run) for run in runs for other_run in other_runs)
        cost += COST_DOUBLED * any(_doubled(*run, *other_run) for run in runs for other_run in other_runs)
    return round(cost, COST_DIGITS)


def _cheapest(link: _Link, tree: _Tree, columns: _Columns, drawn: list[Arrow]) -> Arrow:
    """The cheapest route of a link outside the tree; of equal ones the first."""
    boxes = list(tree.boxes.values())
    ends = tree.boxes[link.source], tree.boxes[link.target]
    others = [(arrow.verb_rect(DRAWN_VERB_PAD), _runs(arrow.path)) for arrow in drawn]  # once, for all the routes
    tried = (Arrow(link.edge, path, link.verb)
             for route in _routes(*ends, boxes, columns) for path in _with_verb(route, link.verb))
    return min(tried, key=lambda arrow: _cost(arrow, ends, boxes, others))


def _draw(tree: _Tree, links: list[_Link], columns: _Columns) -> list[Arrow]:
    """The arrow of every link, in map.json's order. Those of the tree and of the main line come first, since
    they have no choice; every other link is then routed against all that are drawn."""
    paths: dict[_Link, Points] = {}
    for parent in tree.hanging:
        column_right = max(box.x + box.w for box in tree.hanging if box.column == parent.column)
        for child, path in _tree_paths(parent, column_right):
            paths[child.link] = path if child.link.target == child.id else path[::-1]
    neighbours = {frozenset((above.id, below.id)) for above, below in zip(tree.main, tree.main[1:])}
    for link in links:
        if link.ends in neighbours:
            neighbours.remove(link.ends)  # a second link between the two is routed like any other
            paths[link] = _straight(tree.boxes[link.source], tree.boxes[link.target])
    arrows = {link: Arrow(link.edge, paths[link], link.verb) for link in links if link in paths}
    for link in links:
        if link not in arrows:
            arrows[link] = _cheapest(link, tree, columns, list(arrows.values()))
    return [arrows[link] for link in links]


# ---- the whole --------------------------------------------------------------------


@dataclass
class Layout:
    """One view, laid out."""

    boxes: list[Box]     # in the order of their numbers: column by column, each from top to bottom
    arrows: list[Arrow]  # in map.json's order


def layout(nodes: list[dict], edges: list[dict]) -> Layout:
    """Lay out one view. Expects nodes and edges that pass ``validate_map``; an edge from a node to itself
    gets no arrow."""
    links = [_Link(edge) for edge in edges if edge["from"] != edge["to"]]
    tree = _tree(nodes, links)
    columns = _place(tree, links)
    boxes = sorted(tree.boxes.values(), key=lambda box: (box.column, box.y))
    return Layout(boxes, _draw(tree, links, columns))
