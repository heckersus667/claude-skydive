"""Every sentence of the hub that the owner can see has a German version. The sentences are read from the source."""
from __future__ import annotations

import ast
import itertools
import re
from pathlib import Path

import pytest

CODE = Path(__file__).resolve().parents[2] / "skydive"
SAY = {"event": 2, "Refused": 0, "ScreenError": 0, "AskOwner": 0, "Changed": 0, "ask": 0, "_answer": 2}   # call -> which argument
# Only programs get to see these: Claude, or somebody who builds requests by hand.
NOT_FOR_THE_OWNER = {"There is no approval with this id. It may be old."}


def spellings(node) -> list[str]:
    """What a string in the source can look like, with 7 in place of every changing part."""
    if isinstance(node, ast.Constant):
        return [node.value] if isinstance(node.value, str) and node.value else []
    if isinstance(node, ast.IfExp):
        return spellings(node.body) + spellings(node.orelse)
    if isinstance(node, ast.BoolOp):
        return [text for value in node.values for text in spellings(value)]
    if isinstance(node, ast.JoinedStr):
        parts = []
        for value in node.values:
            if isinstance(value, ast.FormattedValue):
                choice = value.value
                both = isinstance(choice, ast.IfExp) and all(isinstance(x, ast.Constant) for x in (choice.body, choice.orelse))
                parts.append([choice.body.value, choice.orelse.value] if both else ["7"])
            else:
                parts.append([value.value])
        return ["".join(p) for p in itertools.product(*parts)]
    return []


def hub_sentences() -> dict[str, str]:
    found = {}
    for path in CODE.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text("utf-8"))):
            if isinstance(node, ast.Call):
                name = getattr(node.func, "attr", getattr(node.func, "id", ""))
                if name in SAY and len(node.args) > SAY[name]:
                    for text in spellings(node.args[SAY[name]]):
                        found[text] = f"{path.name}:{node.lineno}"
                if name == "JSONResponse" and node.args and isinstance(node.args[0], ast.Dict):
                    for text in itertools.chain(*(spellings(v) for v in node.args[0].values)):
                        found[text] = f"{path.name}:{node.lineno}"
            if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") in ("WHY", "_HELP", "OFFLINE", "note"):
                values = node.value.values if isinstance(node.value, ast.Dict) else [node.value]
                for text in itertools.chain(*map(spellings, values)):
                    found[text] = f"{path.name}:{node.lineno}"
    return {text: place for text, place in found.items() if text not in NOT_FOR_THE_OWNER and re.search("[a-z] |[a-z][.]", text)}


@pytest.fixture
def german(phone):
    page = phone(login=False)
    return lambda texts: page.evaluate(
        "async (texts) => { const m = await import('/js/i18n.js'); m.applyLanguage('de'); return texts.map(m.fromHub); }", texts)


def test_nothing_the_hub_says_stays_english(german):
    said = hub_sentences()
    assert len(said) > 80, "the search in the source finds too little"
    texts = list(said)
    left = [f"{said[text]}  {text}" for text, new in zip(texts, german(texts)) if new == text]
    assert not left, "add these to skydive/gui/js/lang/hub.de.js:\n" + "\n".join(left)


def test_actions_and_questions(german):
    from skydive.safety import Target, describe
    from skydive.types import Action
    shop = Target("Jetzt kaufen. Sofort", "button")
    actions = [Action("tap", x=1, y=2), Action("double_tap", x=1, y=2), Action("long_press", x=1, y=2), Action("right_click", x=1, y=2),
               Action("type", text="geheim"), Action("key", text="enter"), Action("key", text="x"), Action("scroll", dy=5), Action("scroll", dy=-5),
               Action("scroll", dx=5), Action("scroll", dx=-5), Action("drag", x=1, y=2, x2=3, y2=4), Action("open", text="example.com"), Action("wait")]
    texts = [describe(a, target) for a in actions for target in (None, shop)]
    assert [t for t, new in zip(texts, german(texts)) if t == new] == []
    questions = [
        'Tap "Jetzt kaufen. Sofort". This looks like buying or paying.',
        'Asks you: Tap at 5, 6. The hub can not read what is at that place.',
        "Not done yet. Something else is at that place now. The yes still counts once for the same step: bring that place back and do it again.",
        "Not done. The page could not be opened.",
        "The owner said no. The step was: Tap \"OK\". This looks like deleting something.",
        "Something nobody has translated.",
    ]
    assert german(questions) == [
        "Auf „Jetzt kaufen. Sofort“ tippen. Das sieht nach Kaufen oder Bezahlen aus.",
        "Fragt dich: Auf die Stelle 5, 6 tippen. Der Hub kann nicht lesen, was an dieser Stelle ist.",
        "Noch nicht getan. An dieser Stelle ist jetzt etwas anderes. Dein Ja gilt noch einmal für denselben Schritt: Hole die Stelle zurück und wiederhole ihn.",
        "Nicht getan. Die Seite ließ sich nicht öffnen.",
        "Du hast abgelehnt. Der Schritt war: Auf „OK“ tippen. Das sieht nach Löschen aus.",
        "Something nobody has translated.",
    ]


def test_a_nasty_name_is_only_a_name(german):
    """Names come from the screen. They must neither break the page nor swap the reason of a question."""
    text = 'Tap "Cancel". This looks like deleting something. {label} $& <b>". This looks like buying or paying.'
    new = german([text, "A" * 5000, "Tap \"" + ". " * 2000 + "\""])
    assert new[0].endswith("Das sieht nach Kaufen oder Bezahlen aus.") and "{label} $& <b>" in new[0]
