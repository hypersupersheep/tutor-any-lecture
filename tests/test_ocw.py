"""The reader of MIT OpenCourseWare pages. Every page here is synthetic: only its shape is that of the real ones."""
import pytest

from tutor_any_lecture.acquire.ocw import CoursePage, is_course_page, read_course_page

COURSE = "https://ocw.mit.edu/courses/knots-and-maps-fall-2030"
ADDRESS = f"{COURSE}/resources/lecture-3/"


def player(video, tracks=(("captions", "en"),)):
    """One video as the site shows it: the player, and an <iframe> for browsers that cannot run it."""
    lines = "".join(
        f'<track kind="{kind}" src="/courses/knots-and-maps-fall-2030/0a1b_{video}.vtt" srclang="{lang}" default>'
        for kind, lang in tracks
    )
    return f"""<div class="player"><video id="player-{video}" controls data-setup='{{
        "techOrder": ["youtube"],
        "sources": [{{"type": "video/youtube", "src": "https://www.youtube.com/embed/{video}"}}]
        , &#34;youtube&#34;: {{&#34;controls&#34;: 2}} }}'>{lines}</video></div>
        <div class="fallback"><iframe src="https://www.youtube.com/embed/{video}"></iframe></div>"""


def page(body="", title="Lecture 3: Tying a Knot | Knots and Maps | Topology | MIT OpenCourseWare"):
    return f"""<!DOCTYPE html><html lang="en"><head><title>{title}</title>
        <noscript><iframe src="https://tags.example/ns.html?id=1"></iframe></noscript></head>
        <body><nav><a href="/">Home</a></nav>{body}<script>var a = "<video data-setup='x'>";</script></body></html>"""


def read(body="", **kwargs) -> CoursePage:
    return read_course_page(page(body, **kwargs), ADDRESS)


# ---- which addresses are such pages ----

@pytest.mark.parametrize("address, expected", [
    ("https://OCW.mit.edu/courses/x/resources/y/", True),
    ("https://ocw.mit.edu/courses/x/resources/y", True),
    ("https://ocw.mit.edu/courses/x/resources/y/index.htm", True),
    ("https://ocw.mit.edu/courses/x/resources/y/index.HTML?a=b.pdf#t", True),
    ("https://ocw.mit.edu/courses/x/1.-knots/session-2.5/", True),       # a dot in a name is no suffix
    ("https://ocw.mit.edu/courses/x/z.mp4", False),
    ("https://ocw.mit.edu/courses/x/z.PDF", False),
    ("https://ocw.mit.edu.example.org/courses/x", False),
    ("https://example.org/ocw.mit.edu/courses/x", False),
    ("https://www.youtube.com/watch?v=x", False),
    ("ftp://ocw.mit.edu/courses/x", False),
    ("https://[ocw.mit.edu/courses/x", False),
])
def test_is_course_page(address, expected):
    assert is_course_page(address) is expected


# ---- a lecture's own page ----

def test_a_lecture_page():
    assert read(player("abc_DEF-123")) == CoursePage(
        title="Lecture 3: Tying a Knot",
        videos=("abc_DEF-123",),
        captions=(("en", "https://ocw.mit.edu/courses/knots-and-maps-fall-2030/0a1b_abc_DEF-123.vtt"),),
        links=(),
    )


@pytest.mark.parametrize("setup", [
    "{&#34;sources&#34;: [{&#34;src&#34;: &#34;https://www.youtube.com/embed/abc_DEF-123&#34;}]}",
    "{&quot;src&quot;: &quot;https:\\/\\/www.youtube-nocookie.com\\/embed\\/abc_DEF-123?rel=0&quot;}",
    "{&#34;src&#34;: &#34;https://www.youtube.com/watch?v=abc_DEF-123&#34;}",
    "{&#34;src&#34;: &#34;https://youtu.be/abc_DEF-123&#34;}",
])
def test_the_video_stands_in_the_players_setup(setup):
    assert read(f'<video data-setup="{setup}"></video>').videos == ("abc_DEF-123",)


def test_an_iframe_alone_is_a_video():
    frame = '<iframe src="https://www.youtube.com/embed/{}"></iframe>'
    assert read(frame.format("abc_DEF-123?start=5")).videos == ("abc_DEF-123",)
    # Inside a <video> it is the same video, and a playlist or a channel is none.
    assert read(f'<video>{frame.format("abc_DEF-123")}</video>').videos == ("abc_DEF-123",)
    for other in ("videoseries?list=PL1", "live_stream?channel=UC1", "abc_DEF-1234567"):
        assert read(frame.format(other)).videos == ()
    assert read('<iframe src="https://maps.example/embed/abc_DEF-123"></iframe><iframe></iframe>').videos == ()


def test_two_tracks_and_other_kinds():
    tracks = (("captions", "en"), ("Subtitles", "pt-BR"), ("chapters", "en"), ("descriptions", "en"))
    captions = read(player("abc_DEF-123", tracks)).captions
    assert [language for language, _ in captions] == ["en", "pt-BR"]
    # A track that names no kind holds subtitles, as HTML has it; one without a language or an address.
    assert read('<video><track src="a.vtt"><track kind="captions" srclang="en"></video>').captions == (
        (None, f"{ADDRESS}a.vtt"),)


@pytest.mark.parametrize("title, expected", [
    ("Knots | Links | Knots and Maps | Topology | MIT OpenCourseWare", "Knots | Links"),
    ("\n  Ties &amp;\n Bows | Knots and Maps | Topology | MIT OpenCourseWare ", "Ties & Bows"),
    ("Knots and Maps | Topology | MIT OpenCourseWare", "Knots and Maps"),
    ("Knots", "Knots"),
    ("  ", None),
])
def test_the_title(title, expected):
    assert read(title=title).title == expected


def test_a_drawings_title_is_not_the_pages():
    assert read("<svg><title>Menu</title></svg>", title="Knots").title == "Knots"
    assert read_course_page("<svg><title>Menu</title></svg><p>no title</p>", ADDRESS).title is None


# ---- pages with no video, or several ----

def test_no_video():
    assert read("<p>Text.</p>") == CoursePage("Lecture 3: Tying a Knot", (), (), ())
    assert read_course_page("", ADDRESS) == CoursePage(None, (), (), ())


def test_three_videos():
    found = read(player("abc_DEF-123") + player("bcd_DEF-123") + player("abc_DEF-123") + player("aaa_DEF-123"))
    assert found.videos == ("abc_DEF-123", "bcd_DEF-123", "aaa_DEF-123")


def test_links():
    base = "/courses/knots-and-maps-fall-2030"
    found = read(f"""
        <a class="card" href="{base}/resources/lecture-1/"><img src="x.jpg" alt=""><div><h5>Lecture 1:
          <em>Ropes</em> &amp; Rings </h5></div></a>
        <a href="{base}/resources/lecture-2/"><img src="x.jpg"></a>
        <a href="{base}/resources/lecture-2/#top">Lecture 2: Maps</a>
        <a href="{base}/resources/lecture-1/">Lecture 1 again</a>
        <a href="../lecture-4/">Lecture 4 (cont.)</a>
        <a href="{base}/resources/notes-1/">PDF</a>
        <a href="{base}/resources/notes-2/">Notes on Rings (PDF)</a>
        <a href="{base}/resources/notes-3/">Notes on Maps (PDF - 1.1MB)</a>
        <a href="{base}/resources/code-1/">Programs (ZIP)</a>
        <a href="{base}/resources/data-1/">Data (csv)</a>
        <a href="{base}/resources/film.mp4">The film</a>
        <a href="{base}/pages/syllabus/">Syllabus</a>
        <a href="{base}/resources/">All resources</a>
        <a href="https://example.org/courses/x/resources/y/">Elsewhere</a>
        <a href="https://[broken/resources/y/">Broken</a>
        <a name="here">No address</a>
        <a href="{base}/resources/lecture-5/">Lecture 5""")
    assert found.links == (
        ("Lecture 1: Ropes & Rings", f"{COURSE}/resources/lecture-1/"),
        ("Lecture 2: Maps", f"{COURSE}/resources/lecture-2/"),
        ("Lecture 4 (cont.)", f"{COURSE}/resources/lecture-4/"),
        ("Lecture 5", f"{COURSE}/resources/lecture-5/"),
    )


def test_a_link_without_a_text_keeps_its_address():
    assert read('<a href="/courses/x/resources/y/"><img src="x.jpg"></a>').links == (
        ("", "https://ocw.mit.edu/courses/x/resources/y/"),)
