"""Small pieces: addresses, keys, pictures and the wire format."""
import pytest
from PIL import Image, ImageDraw

from skydive.screens import ScreenError
from skydive.screens.images import calm, make_frame, small_enough, target_changed, to_jpeg
from skydive.screens.keys import parse_key
from skydive.screens.web import web_url
from skydive.screens.wire import BadAction, action_dict, action_from, pack, unpack
from skydive.types import Action, Element


def picture(*boxes, text=""):
    image = Image.new("RGB", (400, 800), "white")
    draw = ImageDraw.Draw(image)
    for box in boxes:
        draw.rectangle(box, fill="black")
    draw.text((180, 400), text, fill="black")
    return make_frame(to_jpeg(image))


@pytest.mark.parametrize("text, url", [("example.com", "https://example.com"), ("http://example.com/a?b", "http://example.com/a?b"), ("bücher.example", "https://bücher.example"), ("http://[2606:4700::1]/", "http://[2606:4700::1]/")])
def test_web_addresses(text, url):
    assert web_url(text) == url


@pytest.mark.parametrize("text", ["javascript:alert(1)", "file:///etc/passwd", "data:text/html,x", "chrome://gpu", "../evil", "https://", "https://..", "hello world", "ftp://example.com", "tel:110"])
def test_other_addresses_are_refused(text):
    with pytest.raises(ScreenError):
        web_url(text)


def test_keys():
    assert parse_key("Ctrl+Shift+T") == (["ctrl", "shift"], "t")
    assert parse_key("page_down") == ([], "pagedown") and parse_key("Escape") == ([], "esc")
    assert parse_key("ctrl++") == (["ctrl"], "+")
    for wrong in ("", "ctrl+rm -rf", "enter+a", "launch"):
        with pytest.raises(ScreenError):
            parse_key(wrong)


@pytest.mark.parametrize("data", [None, [], {}, {"action": "shell", "text": "ls"}, {"action": "tap"}, {"action": "tap", "x": 1}, {"action": "tap", "x": -1, "y": 2}, {"action": "tap", "x": True, "y": 2},
                                  {"action": "tap", "x": float("nan"), "y": 2}, {"action": "type"}, {"action": "type", "text": "x" * 4001}, {"action": "drag", "x": 1, "y": 1}, {"action": "scroll"}, {"action": "wait", "ms": 10**9}])
def test_bad_actions_are_refused(data):
    with pytest.raises(BadAction):
        action_from(data)


def test_the_wire():
    action = Action("scroll", 5, 5, dy=-300)
    assert action_from(action_dict(action)) == action
    assert unpack(pack({"screen": "ä"}, b"jpeg")) == ({"screen": "ä"}, b"jpeg")
    for wrong in (b"", b"\x00\x00\x00\xff{}", b"\xff\xff\xff\xff"):
        with pytest.raises(ValueError):
            unpack(wrong)


def test_only_a_change_at_the_target_counts():
    before = picture((20, 20, 60, 60))
    far_away, close = picture((20, 20, 60, 60), (300, 700, 380, 780)), picture((20, 20, 60, 60), (150, 380, 250, 430))
    tap = Action("tap", 500, 500)
    assert target_changed(before, far_away, tap) is None
    assert target_changed(before, close, tap)
    assert not calm(before, far_away) and calm(before, picture((20, 20, 60, 60)))


def test_a_changed_name_counts_even_when_the_pixels_are_close():
    image = to_jpeg(Image.new("RGB", (100, 200), "white"))
    one = make_frame(image, (Element(1, "button", "Save", (400, 400, 600, 600)),))
    two = make_frame(image, (Element(1, "button", "Pay", (400, 400, 600, 600)),))
    assert target_changed(one, two, Action("tap", 500, 500))


def test_big_pictures_shrink():
    import os

    frame = make_frame(to_jpeg(Image.frombytes("RGB", (900, 1600), os.urandom(900 * 1600 * 3)), 90))
    data, _, _ = small_enough(frame, 80_000)
    assert len(data) <= 80_000 < len(frame.jpeg)
