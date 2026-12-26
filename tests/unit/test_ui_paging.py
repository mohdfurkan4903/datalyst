from tests.unit.test_ui import SHOP, FakeClient, _entry, _page


def _click(test, label):
    next(b for b in test.button if b.label == label).click().run()
    assert not test.exception, test.exception


def test_older_questions_can_be_reached():
    from ui.views.history import render

    made = [
        {**_entry(n, f"Question {n}"), "created_at": "2026-04-01T10:00:00Z"}
        for n in range(150, 0, -1)
    ]

    def history(limit, offset, **_):
        return made[offset : offset + limit]

    fake = FakeClient(sources__all=[SHOP], questions__history=history)
    test = _page(fake, render).run()
    assert not test.exception, test.exception
    shown = lambda: list(test.dataframe[0].value["Question"])
    assert shown()[0] == "Question 150" and len(shown()) == 100
    assert "Newer" not in [b.label for b in test.button]
    _click(test, "Older")
    assert shown() == [f"Question {n}" for n in range(50, 0, -1)]
    assert "Older" not in [b.label for b in test.button]
    _click(test, "Newer")
    assert shown()[0] == "Question 150"
    _click(test, "Older")
    test.selectbox[0].select("shop").run()  # another list starts at its newest
    assert shown()[0] == "Question 150"


def test_a_short_list_has_no_buttons():
    from ui.views.history import render

    entry = {**_entry(1, "One?"), "created_at": "2026-04-01T10:00:00Z"}
    fake = FakeClient(sources__all=[SHOP], questions__history=[entry])
    test = _page(fake, render).run()
    assert not {"Older", "Newer"} & {b.label for b in test.button}
