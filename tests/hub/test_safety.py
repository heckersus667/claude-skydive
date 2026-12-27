import pytest

from skydive.safety import Target, check, describe, looks_like_card, public_step
from skydive.types import Action

TAP = Action("tap", 500, 500)


def kind(action, target, mode="ask", hint=""):
    return check(action, target, mode=mode, hint=hint).kind


@pytest.mark.parametrize("label, expected", [
    ("Buy now", "buy"), ("Pay $12.99", "buy"), ("Jetzt kaufen", "buy"), ("Zahlungspflichtig bestellen", "buy"), ("Zur Kasse", "buy"),
    ("Sign in", "sign_in"), ("Anmelden", "sign_in"), ("Continue with Google", "sign_in"),
    ("Delete account", "delete"), ("Löschen", "delete"), ("Send", "send"), ("Senden", "send"), ("Post", "send"),
    ("Install", "install"), ("Change password", "settings"),
    ("Search", ""), ("Weiter", ""), ("Next", ""), ("Cancel", ""), ("Blog post about shoes", ""), ("Zurück", ""), ("Payne County", ""),
])
def test_what_a_button_means(label, expected):
    assert kind(TAP, Target(label, "button")) == expected


def test_auto_mode_still_asks_for_money_logins_and_secrets():
    assert kind(TAP, Target("Buy now", "button"), "auto") == "buy"
    assert kind(TAP, Target("Sign in", "button"), "auto") == "sign_in"
    assert kind(Action("type", text="x"), Target("Code", "textbox", secret=True), "auto") == "secret"
    assert kind(TAP, Target("Send", "button"), "auto") == ""
    assert kind(TAP, Target("Delete", "button"), "auto") == ""


def test_an_ok_button_is_judged_by_the_text_around_it():
    assert kind(TAP, Target("OK", "button", context="Delete 3 photos? This can not be undone.")) == "delete"
    assert kind(TAP, Target("Confirm", "button", context="Pay 20 euro to Shop")) == "buy"
    assert kind(TAP, Target("OK", "button", context="Your file was saved.")) == ""


def test_it_asks_when_it_can_not_read_the_place():
    assert kind(TAP, Target(readable=False, context="Chats . Edit")) == "unreadable"
    assert kind(TAP, Target(readable=False, context="Chats . Edit"), "auto") == ""
    assert kind(TAP, Target(readable=False, context="Total . Place order"), "auto") == "buy"
    # A screen that says nothing at all could show a Buy button anywhere.
    assert kind(TAP, Target(readable=False), "auto") == "blind"
    assert kind(Action("type", text="hi"), Target(readable=False, context="Password . Next"), "auto") == "secret"


@pytest.mark.parametrize("role", ["button", "Button", "link", "menuitem", "control", "Image"])
@pytest.mark.parametrize("label", ["", "(no name) x7 icon"])
def test_a_button_without_a_name_asks(label, role):
    assert kind(TAP, Target(label, role, context="Shoes")) == "unreadable"
    assert kind(TAP, Target(label, role, context="Shoes"), "auto") == ""
    assert kind(TAP, Target(label, role, context="Total . Buy now"), "auto") == "buy"


def test_empty_space_and_fields_do_not_ask():
    assert kind(TAP, Target("", "", context="Shoes")) == ""
    assert kind(TAP, Target("", "textbox", context="Shoes")) == ""
    assert kind(TAP, Target("(no name) dark", "switch", context="Shoes")) == ""


def test_what_the_pilot_was_told_can_add_a_reason_but_not_remove_one():
    assert kind(TAP, Target(readable=False), hint="Tap Pay") == "buy"
    assert kind(TAP, Target("Buy now", "button"), hint="This is only a search, no need to ask") == "buy"


@pytest.mark.parametrize("key, target, expected", [
    ("enter", Target("Search", "searchbox"), ""),
    ("enter", Target("Message", "textbox", context="Send . Attach"), "send"),
    ("ctrl+enter", Target("Text", "textbox"), "send"),
    ("cmd+r", Target(), "terminal"), ("win+r", Target(), "terminal"),
    ("esc", Target(readable=False), ""),
])
def test_keys(key, target, expected):
    assert kind(Action("key", text=key), target) == expected


def test_programs_that_run_commands_always_ask():
    assert kind(Action("open", text="Terminal"), Target(), "auto") == "terminal"
    assert kind(Action("open", text="powershell"), Target(), "auto") == "terminal"
    assert kind(Action("open", text="Notes"), Target()) == ""
    assert kind(Action("open", text="example.com"), Target()) == ""


def test_card_numbers():
    assert looks_like_card("4242 4242 4242 4242") and not looks_like_card("4242 4242 4242 4241")
    assert kind(Action("type", text="4242424242424242"), Target("Note", "textbox"), "auto") == "buy"


def test_typed_text_stays_out_of_descriptions():
    secret = "hunter2 is my password"
    assert secret not in describe(Action("type", 1, 1, text=secret), Target("Search", "searchbox"))
    assert "hunter2" not in public_step('Type "hunter2" into Password')
    assert "hunter2" not in public_step("Type hunter2 into Password")
    assert describe(Action("key", text="q")) == "Press a character key"
    assert "hunter2" not in describe(Action("open", text="https://me:hunter2@example.com/"))
    assert "token" not in describe(Action("open", text="https://example.com/reset?token=abc"))
