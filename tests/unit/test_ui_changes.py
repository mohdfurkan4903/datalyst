"""The list of who changed what, under Activity."""

from tests.unit.test_ui import FakeClient, _page
from ui.views import changes


def _entry(number: int) -> dict:
    return {
        "id": number,
        "at": "2026-12-26T10:00:00Z",
        "person": "ada@x.io",
        "action": "Deleted a group",
        "target": "Sales",
        "details": "",
        "reference": "5f0c",
    }


def _click(test, label):
    next(b for b in test.button if b.label == label).click().run()
    assert not test.exception, test.exception


def test_older_changes_are_a_page_away():
    asked = []

    def answer(**params):
        asked.append((params["search"], params["before"]))
        older = params["before"] is not None
        return [_entry(5)] if older else [_entry(n) for n in range(300, 200, -1)]

    test = _page(FakeClient(activity__changes=answer), changes.render).run()
    assert not test.exception, test.exception
    assert set(test.dataframe[0].value["Person"]) == {"ada@x.io"}
    _click(test, "Older")
    assert asked[-1] == ("", 201)
    assert [b.label for b in test.button] == ["Newer"]
    _click(test, "Newer")
    assert asked[-1] == ("", None)
    test.text_input[0].input("sales").run()
    assert asked[-1] == ("sales", None)


def test_nothing_found_is_said():
    test = _page(FakeClient(activity__changes=[]), changes.render).run()
    assert not test.exception and not test.dataframe
