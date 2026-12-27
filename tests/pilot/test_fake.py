import pytest

from skydive.pilot import make_pilot
from skydive.types import Action, Element, Frame

SCREEN = Frame("1", b"", 390, 844, 0.0, (
    Element(1, "button", "Send", (800, 900, 980, 960)), Element(2, "textbox", "Message", (20, 900, 780, 960)),
    Element(3, "button", "Delete", (10, 100, 90, 140)), Element(4, "button", "Delete", (10, 200, 90, 240)),
    Element(5, "searchbox", "Search", (10, 20, 900, 60))))


async def next_action(step, history=()):
    return (await make_pilot("fake").next_action(instruction=step, frame=SCREEN, history=list(history))).action


@pytest.mark.parametrize("step", ["Tap Send", 'Click "Send"', "tap the send button", "Tippe auf Send", "Press Send"])
async def test_taps_the_middle(step):
    assert await next_action(step) == Action("tap", x=890, y=930)


async def test_types_after_tapping_the_field():
    step = 'Type "hi there" into the Message field'
    tap = await next_action(step)
    assert tap == Action("tap", x=400, y=930)
    typed = await next_action(step, [tap])
    assert typed == Action("type", text="hi there")
    assert (await next_action(step, [tap, typed])).action == "done"


async def test_types_where_the_cursor_is_if_no_field_is_named():
    assert await next_action('Type "red shoes"') == Action("type", text="red shoes")


@pytest.mark.parametrize("step", ["Tap Buy", "Tap Delete", "Do something nice", ""])
async def test_asks_when_missing_or_unclear(step):
    assert (await next_action(step)).action == "ask"


async def test_the_rest():
    assert await next_action("Press Enter") == Action("key", text="enter")
    assert await next_action("Open example.com") == Action("open", text="example.com")
    assert (await next_action("Scrolle nach unten")).dy > 0 > (await next_action("Scroll up")).dy
    assert (await next_action("Tap Send", [Action("tap", x=890, y=930)])).action == "done"
