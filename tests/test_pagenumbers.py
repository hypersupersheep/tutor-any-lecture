"""The number printed on the pages of a deck, found by its place: the functions alone, without a PDF."""

import pytest

from tutor_any_lecture.pagenumbers import number_every_page, number_words, printed_numbers

PAGE = (0, 0, 1000, 1000)  # a page on which 4 points are the 0.4 percent of "one place"


def word(text, x0=900, x1=910, bottom=960):
    # local helper: a word as pdfplumber's extract_words() gives it, 10 points high
    return {"text": text, "x0": x0, "x1": x1, "top": bottom - 10, "bottom": bottom}


def printed(pages):
    """The printed number of each page; ``pages`` holds the words of each."""
    return printed_numbers([number_words(words, PAGE) for words in pages])


def at_one_place(numbers):
    return [[] if number is None else [word(str(number))] for number in numbers]


def labels(pages):
    return number_every_page(printed(pages))


# ---- the words -------------------------------------------------------------------


@pytest.mark.parametrize("text, number", [
    ("7", 7), ("12", 12), ("131", 131), ("12/31", 12), ("7/131", 7),
    ("-7-", 7), ("–7–", 7), ("—7—", 7), ("|7|", 7), ("7|", 7), ("|7", 7), ("-7", 7), ("7—", 7), ("|12/31", 12),
    ("第7页", 7), ("第7頁", 7), ("第7页/共45页", 7), ("第12頁,共45頁", 12),
    ("7.", None), ("1.5", None), ("3-12", None), ("2026", None), ("12/2026", None),
    ("2026/12", None), ("7/", None), ("p7", None), ("(7)", None), ("第7", None), ("第2026页", None),
])
def test_what_is_a_number_word(text, number):
    assert [found.number for found in number_words([word(text)], PAGE)] == ([] if number is None else [number])


@pytest.mark.parametrize("top, bottom, counts", [
    (20, 30, True), (185, 199, True), (190, 201, False), (500, 510, False), (799, 815, False), (801, 815, True),
])
def test_only_the_top_and_the_bottom_fifth_count(top, bottom, counts):
    here = {"text": "7", "x0": 900, "x1": 910, "top": top, "bottom": bottom}
    assert len(number_words([here], PAGE)) == counts
    there = {"text": "7", "x0": 1000, "x1": 1010, "top": top + 700, "bottom": bottom + 700}
    assert number_words([there], (100, 700, 1100, 1700)) == number_words([here], PAGE)


def test_places_are_shares_of_the_page():
    [found] = number_words([{"text": "7", "x0": 300, "x1": 320, "top": 135, "bottom": 140}], (100, 50, 500, 150))
    assert found == (7, 0.5, 0.525, 0.55, 0.9)


def sized(text, x0, size, bottom=100):
    # local helper: a word ``size`` high, each letter half as wide
    return {"text": text, "x0": x0, "x1": x0 + size / 2 * len(text), "top": bottom - size, "bottom": bottom}


@pytest.mark.parametrize("words, expected", [
    ([sized("Problem", 50, 60), sized("5", 275, 60)], []),
    ([sized("5", 50, 60), sized("Introduction", 95, 60)], []),
    ([sized("5", 50, 60), sized("Introduction", 95, 60), sized("7", 950, 20, bottom=980)], [7]),
    ([sized("5", 50, 60)], [5]),
    ([sized("5", 50, 60), sized("Introduction", 280, 60)], [5]),
    ([sized("Slide", 50, 25, bottom=980), sized("5", 125, 25, bottom=980)], [5]),
], ids=["behind", "before", "corner", "alone", "far", "small"])
def test_a_number_in_a_title_counts_no_pages(words, expected):
    assert [found.number for found in number_words(iter(words), PAGE)] == expected


@pytest.mark.parametrize("size, gap, height, bottom, counts", [
    (41, 15, 41, 100, False), (40, 15, 40, 100, True),  # higher than 0.04 of the page
    (60, 59, 60, 100, False), (60, 61, 60, 100, True),  # no further away than the number is high
    (60, 15, 65, 100, False), (60, 15, 67, 100, True),  # as high as the number, within a tenth
    (60, 15, 60, 105, False), (60, 15, 60, 107, True),  # on its line
])
def test_the_bounds_of_a_title(size, gap, height, bottom, counts):
    number = sized("5", 50, size)
    words = [number, sized("Trade", number["x1"] + gap, height, bottom)]
    assert len(number_words(words, PAGE)) == counts
    # The page may start anywhere.
    moved = [{**w, "x0": w["x0"] + 100, "x1": w["x1"] + 100, "top": w["top"] + 700, "bottom": w["bottom"] + 700}
             for w in words]
    assert len(number_words(moved, (100, 700, 1100, 1700))) == counts


# ---- the numbering ---------------------------------------------------------------


@pytest.mark.parametrize("numbers, expected", [
    ([1, 2, 2, 2, 3, 4], [1, 2, 2, 2, 3, 4]),
    ([1, 2, 3, 5, 6, 7, 11, 12], [1, 2, 3, 5, 6, 7, 11, 12]),
    ([None, 2, 3, 4], [1, 2, 3, 4]),
    ([None, None, 1, 2, 3, 4], [1, 1, 1, 2, 3, 4]),
    ([1, None, 3, None, 4, 5], [1, 2, 3, 3, 4, 5]),
    ([1, 2, 3, None, None], [1, 2, 3, 4, 5]),
    ([1, 2, 9, 4, 5], [1, 2, 3, 4, 5]),
])
def test_the_numbering_of_a_deck(numbers, expected):
    assert labels(at_one_place(numbers)) == expected


@pytest.mark.parametrize("numbers", [
    [2, 4, 6, 8],
    [1, 5, 9, 13],
    [3, 3, 3, 3],
    [5, 4, 3, 2, 1],
    [1, None, 2, None, 3, None],
    [1, 2],
    [None, None, None],
    [],
])
def test_these_number_no_deck(numbers):
    assert printed(at_one_place(numbers)) == [None] * len(numbers)


# Each pair lies on the two sides of one bound: the first numbers a deck, the second does not.
@pytest.mark.parametrize("numbers, just_not", [
    ([1, 2, 3], [1, 2]),  # at least 3 pages
    ([1, 2, 3, None, None], [1, 2, 3, 4, None, None, None]),  # 60 percent of all pages
    ([1, 1, 2, 2, 3, 3], [1, 1, 1, 2, 2, 3, 3]),  # half of the numbers are different
    ([1, 2, 3, 4, 6, 8], [1, 2, 3, 5, 7]),  # 6 in 10 steps are 0 or 1 a page: 3 of 5, 2 of 4
    ([*range(1, 11), *[99] * 7, *range(18, 28)], [*range(1, 11), *[99] * 8, *range(19, 29)]),  # 8 pages back
], ids=["pages", "share", "different", "steps", "look-back"])
def test_the_bounds_of_a_numbering(numbers, just_not):
    chain = [None if number == 99 else number for number in numbers]
    assert printed(at_one_place(numbers)) == chain
    assert printed(at_one_place(just_not)) == [None] * len(just_not)


@pytest.mark.parametrize("numbers, expected", [
    ([1, 2, 3, 7], [1, 2, 3, 7]),  # by 4 at most to the next page
    ([1, 2, 3, 8], [1, 2, 3, None]),
    ([1, 2, 3, None, 10], [1, 2, 3, None, 10]),  # by 7 at most to the page after it
    ([1, 2, 3, None, 11], [1, 2, 3, None, None]),
    ([1, 7, 8, 9, 10], [None, 7, 8, 9, 10]),  # 1 and 7 give 8 equally long chains: the nearer number counts
    ([1, 2, 4, 3, 5], [1, 2, 4, None, 5]),  # 4 and 3 give equally long chains: the shorter step wins
])
def test_how_far_a_number_rises(numbers, expected):
    assert printed(at_one_place(numbers)) == expected


@pytest.mark.parametrize("edge", ["right", "centre", "left"])
def test_a_number_grows_with_its_digits(edge):
    def place(number):
        width = 20 * len(str(number))
        x0 = {"right": 900 - width, "centre": 900 - width / 2, "left": 900}[edge]
        return word(str(number), x0, x0 + width)

    assert labels([[place(number)] for number in range(8, 13)]) == [8, 9, 10, 11, 12]


@pytest.mark.parametrize("dx, dy, same", [
    (3.9, 0, True), (0, 3.9, True), (4.1, 0, False), (0, 4.1, False),
])
def test_how_near_one_place_is(dx, dy, same):
    # Every second page prints its number a little to the right, or lower.
    pages = [[word(str(n), 900 + dx * (n % 2), 908 + dx * (n % 2), 960 + dy * (n % 2))] for n in range(1, 7)]
    assert printed(pages) == ([1, 2, 3, 4, 5, 6] if same else [None] * 6)


@pytest.mark.parametrize("at", [900 + tenth / 2 for tenth in range(9)])
def test_a_place_is_never_cut_in_two(at):
    # Wherever on the page the place is, words up to half the 0.4 percent apart are found together.
    places = [at + 1.9 * (n % 2) for n in range(1, 7)]
    pages = [[word(str(n), place, place + 8, place)] for n, place in enumerate(places, start=1)]
    assert printed(pages) == [1, 2, 3, 4, 5, 6]


def test_the_longest_chain_wins():
    year = word("26", 60, 80)  # stands still, and stands first on every page

    def axis(n):
        # the numbers under a chart, on two pages of three
        return [word(str(10 * k), 200 + 60 * k, 215 + 60 * k, 900) for k in range(6)] if n % 3 else []

    def part(n):
        # a second count, on fewer pages, that would number the deck alone
        return [word(str(n + 20), 120, 140)] if n > 3 else []

    pages = [[year, *axis(n), *part(n), word(str(n))] for n in range(1, 11)]
    assert printed(pages) == list(range(1, 11))
    assert printed([words[:-1] for words in pages]) == [None, None, None, *range(24, 31)]


def test_of_equal_chains_the_first_found_wins():
    pages = [[word(str(n), 100, 110), word(str(n + 40))] for n in range(1, 6)]
    assert [printed(pages) for _ in range(3)] == [[1, 2, 3, 4, 5]] * 3
    pages.append([word("99")])  # a longer row, but no longer chain
    assert printed(pages) == [1, 2, 3, 4, 5, None]


def test_a_deck_without_a_numbering_gets_no_number():
    assert number_every_page([None, None]) == [None, None]
    assert number_every_page([]) == []
