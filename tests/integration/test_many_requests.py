import threading
from concurrent.futures import ThreadPoolExecutor

from datalyst.core.models.source_choice import SourceSuggestion

PEOPLE_WAITING = 60
MOST_SECONDS = 20


def test_others_can_work_while_many_wait_for_the_model(api, analyst, monkeypatch):
    all_wait = threading.Barrier(PEOPLE_WAITING + 1)
    model_answers = threading.Event()

    def slow_answer(*args):
        all_wait.wait(MOST_SECONDS)
        model_answers.wait(MOST_SECONDS)
        return SourceSuggestion(question="How many?")

    monkeypatch.setattr(api.app.state.services.questions, "ask_anywhere", slow_answer)

    def ask(_):
        return api.post("/api/ask", headers=analyst, json={"question": "How many?"})

    with ThreadPoolExecutor(PEOPLE_WAITING) as people:
        answers = people.map(ask, range(PEOPLE_WAITING), timeout=3 * MOST_SECONDS)
        try:
            all_wait.wait(MOST_SECONDS)
            assert api.get("/api/sources", headers=analyst).status_code == 200
        finally:
            model_answers.set()
        assert {answer.status_code for answer in answers} == {200}
