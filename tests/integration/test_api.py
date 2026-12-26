import io
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from urllib.parse import urlsplit

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from fastapi.testclient import TestClient
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from openpyxl import Workbook
from psycopg_pool import PoolTimeout

from datalyst.connectors.postgres import PostgresDataSource
from datalyst.core.exceptions import DatabaseUnreachableError, QueryExecutionError
from datalyst.llm.usage import UsageCounter
from datalyst.metastore.repositories.sources import SourceRepository
from datalyst.services.analyst import AnalystService
from tests.integration.api_client import ANALYST_PASSWORD, login, user_id
from tests.integration.conftest import READ_ONLY_ROLE, with_database
from tests.unit.fakes import sql_reply

pytestmark = pytest.mark.integration


def test_health_and_ready(api):
    assert api.get("/health").json()["status"] == "ok"
    assert api.get("/ready").json() == {"status": "ready"}


def test_login_and_sessions(api, admin):
    bad = api.post(
        "/api/auth/login", json={"email": "admin@example.com", "password": "nope"}
    )
    assert bad.status_code == 401
    assert bad.json()["error"]["type"] == "AuthenticationError"
    assert api.get("/api/auth/me").status_code == 401
    assert (
        api.get("/api/auth/me", headers={"Authorization": "Bearer junk"}).status_code
        == 401
    )

    me = api.get("/api/auth/me", headers=admin).json()
    assert me["user"]["email"] == "admin@example.com"
    assert me["admin"] is True


def test_analysts_cannot_use_admin_endpoints(api, analyst):
    assert api.get("/api/users", headers=analyst).status_code == 403
    assert (
        api.post(
            "/api/sources", headers=analyst, json={"name": "x", "url": "postgresql://x"}
        ).status_code
        == 403
    )
    assert api.get("/api/history?everyone=true", headers=analyst).status_code == 403


def test_source_creation_tests_the_connection(api, admin):
    response = api.post(
        "/api/sources",
        headers=admin,
        json={
            "name": "broken",
            "url": "postgresql://nobody:x@localhost:1/none?connect_timeout=1",
        },
    )
    assert response.status_code == 400
    assert response.json()["error"]["message"].startswith("Could not connect")
    unsupported = api.post(
        "/api/sources", headers=admin, json={"name": "m", "url": "cassandra://h/db"}
    )
    assert unsupported.status_code == 400


def test_sources_can_be_limited_to_picked_users(api, admin, analyst, shop):
    assert [s["name"] for s in api.get("/api/sources", headers=analyst).json()] == [
        "shop"
    ]
    limited = api.put(
        f"/api/sources/{shop}/access",
        headers=admin,
        json={"open_to_all": False, "user_ids": []},
    )
    assert limited.json() == {"open_to_all": False, "user_ids": [], "group_ids": []}
    assert api.get("/api/sources", headers=analyst).json() == []
    assert (
        api.post(
            f"/api/sources/{shop}/ask", headers=analyst, json={"question": "hi"}
        ).status_code
        == 403
    )
    assert (
        api.put(
            f"/api/sources/{shop}/access",
            headers=analyst,
            json={"open_to_all": True},
        ).status_code
        == 403
    )

    picked = user_id(api, admin)
    api.put(
        f"/api/sources/{shop}/access",
        headers=admin,
        json={"open_to_all": False, "user_ids": [picked]},
    )
    assert api.get(f"/api/sources/{shop}/access", headers=admin).json() == {
        "open_to_all": False,
        "user_ids": [picked],
        "group_ids": [],
    }
    assert len(api.get("/api/sources", headers=analyst).json()) == 1


def test_agent_repairs_unknown_tables_and_writes_are_refused(
    api, analyst, shop, replies
):
    replies(
        sql_reply("SELECT count(*) FROM public.order_lines"),
        sql_reply("SELECT status, count(*) AS n FROM public.orders GROUP BY status"),
    )
    answer = api.post(
        f"/api/sources/{shop}/ask",
        headers=analyst,
        json={"question": "Orders per status?"},
    ).json()

    assert answer["attempts"] == 2
    assert answer["result"]["row_count"] == 4
    assert 'Table "public.order_lines" does not exist' in replies.llm.prompts[1]

    unknown = api.post(
        f"/api/sources/{shop}/query",
        headers=analyst,
        json={"sql": "SELECT * FROM public.nope"},
    )
    assert unknown.status_code == 400
    allowed = api.post(
        f"/api/sources/{shop}/query",
        headers=analyst,
        json={"sql": "SELECT sum(id)::numeric / 2 AS half FROM public.orders"},
    )
    assert allowed.json()["rows"] == [[1000500.0]]
    unsafe = api.post(
        f"/api/sources/{shop}/query",
        headers=analyst,
        json={"sql": "DELETE FROM public.orders"},
    )
    assert unsafe.status_code == 400


def test_asking_a_mysql_source(api, admin, analyst, replies, mysql_shop):
    created = api.post(
        "/api/sources",
        headers=admin,
        json={"name": "mysql-shop", "url": mysql_shop["read_only"]},
    )
    assert created.status_code == 201, created.text
    source = created.json()["id"]
    assert created.json()["kind"] == "mysql"

    replies(
        sql_reply("SELECT COUNT(*) FROM `order_lines`"),
        sql_reply("SELECT `status`, COUNT(*) AS n FROM `orders` GROUP BY `status`"),
    )
    answer = api.post(
        f"/api/sources/{source}/ask",
        headers=analyst,
        json={"question": "Orders per status?"},
    ).json()

    assert answer["attempts"] == 2
    assert answer["result"]["row_count"] == 4
    assert "order_lines" in replies.llm.prompts[1]
    assert mysql_shop["database"] + ".orders" in answer["tables"]
    # MariaDB servers are named as such, so the model writes their dialect.
    assert "MySQL" in replies.llm.prompts[0] or "MariaDB" in replies.llm.prompts[0]
    blocked = api.post(
        f"/api/sources/{source}/query",
        headers=analyst,
        json={"sql": "SELECT SLEEP(5)"},
    )
    assert blocked.status_code == 400


ORDERS_CSV = b"""Order ID,Customer,Total
1,Ann,10.5
2,Bob,20
3,Ann,7.25
"""


def upload(api, headers, name, filename="orders.csv", content=ORDERS_CSV):
    return api.post(
        "/api/sources/upload",
        headers=headers,
        data={"name": name},
        files={"file": (filename, content, "text/csv")},
    )


def test_uploaded_csv_files_become_a_source_people_can_ask(
    api, admin, analyst, replies, files_dir
):
    created = upload(api, admin, "sales-files")
    assert created.status_code == 201, created.text
    source = created.json()["id"]
    assert created.json()["kind"] == "files"
    assert len(list(files_dir.iterdir())) == 1

    replies(
        sql_reply("SELECT * FROM main.orderz"),
        sql_reply(
            "SELECT customer, SUM(total) AS spent FROM main.orders GROUP BY 1 ORDER BY 1"
        ),
    )
    answer = api.post(
        f"/api/sources/{source}/ask",
        headers=analyst,
        json={"question": "Spend per customer?"},
    ).json()

    assert answer["attempts"] == 2
    assert answer["result"]["rows"] == [["Ann", 17.75], ["Bob", 20.0]]
    assert 'Table "main.orderz" does not exist' in replies.llm.prompts[1]
    assert "DuckDB" in replies.llm.prompts[0]
    blocked = api.post(
        f"/api/sources/{source}/query",
        headers=analyst,
        json={"sql": "SELECT * FROM read_csv('/etc/passwd')"},
    )
    assert blocked.status_code == 400


def workbook_bytes():
    workbook = Workbook()
    customers = workbook.active
    customers.title = "Customers"
    customers.append(["Customer ID", "Name"])
    customers.append([1, "Ann"])
    customers.append([2, "Bob"])
    orders = workbook.create_sheet("Orders")
    orders.append(["Order ID", "Customer ID", "Total"])
    for row in ((10, 1, 10.5), (11, 1, 7.25), (12, 2, 20)):
        orders.append(row)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def test_an_uploaded_excel_workbook_gives_one_table_per_sheet(
    api, admin, analyst, replies
):
    created = upload(api, admin, "workbook", "shop.xlsx", workbook_bytes())
    assert created.status_code == 201, created.text
    source = created.json()["id"]

    replies(
        sql_reply(
            "SELECT c.name, SUM(o.total) AS spent FROM main.customers c "
            "JOIN main.orders o ON o.customer_id = c.customer_id GROUP BY 1 ORDER BY 1"
        )
    )
    answer = api.post(
        f"/api/sources/{source}/ask",
        headers=analyst,
        json={"question": "Spend per customer?"},
    ).json()

    assert answer["result"]["rows"] == [["Ann", 17.75], ["Bob", 20.0]]
    tables = [
        f["table"]
        for f in api.get(f"/api/sources/{source}/files", headers=admin).json()
    ]
    assert tables == ["customers", "orders"]


def parquet_bytes(table):
    buffer = io.BytesIO()
    pq.write_table(table, buffer)
    return buffer.getvalue()


def test_an_uploaded_parquet_file_can_be_asked_and_added_to(
    api, admin, analyst, replies
):
    orders = pa.table(
        {
            "Order ID": [10, 11, 12],
            "Customer": ["Ann", "Ann", "Bob"],
            "Total": [10.5, 7.25, 20.0],
            "Items": pa.array([["pen"], ["ink", "pad"], []], pa.list_(pa.string())),
            "Placed At": pa.array(
                [1_700_000_000_000_000] * 3, pa.timestamp("us", tz="UTC")
            ),
        }
    )
    created = upload(
        api, admin, "parquet-files", "orders.snappy.parquet", parquet_bytes(orders)
    )
    assert created.status_code == 201, created.text
    source = created.json()["id"]

    replies(
        sql_reply(
            "SELECT customer, SUM(total) AS spent, MAX(items) AS items, "
            "MIN(placed_at) AS placed_at FROM main.orders GROUP BY 1 ORDER BY 1"
        )
    )
    answer = api.post(
        f"/api/sources/{source}/ask",
        headers=analyst,
        json={"question": "Spend per customer?"},
    ).json()
    assert answer["result"]["rows"] == [
        ["Ann", 17.75, '["pen"]', "2023-11-14T22:13:20"],
        ["Bob", 20.0, "[]", "2023-11-14T22:13:20"],
    ]

    customers = pa.table({"Customer": ["Ann", "Bob"], "City": ["Pune", "Oslo"]})
    added = api.post(
        f"/api/sources/{source}/files",
        headers=admin,
        files={
            "file": (
                "customers.pq",
                parquet_bytes(customers),
                "application/octet-stream",
            )
        },
    )
    assert added.status_code == 201, added.text
    tables = [
        f["table"]
        for f in api.get(f"/api/sources/{source}/files", headers=admin).json()
    ]
    assert tables == ["customers", "orders"]


def test_files_can_be_added_replaced_and_removed(api, admin, analyst, files_dir):
    source = upload(api, admin, "sales-files").json()["id"]

    added = api.post(
        f"/api/sources/{source}/files",
        headers=admin,
        files={"file": ("customers.csv", b"id,name\n1,Ann\n", "text/csv")},
    )
    assert added.status_code == 201, added.text
    assert added.json()[0]["table"] == "customers"
    again = api.post(
        f"/api/sources/{source}/files",
        headers=admin,
        files={"file": ("customers.csv", b"id,name\n1,Ann\n2,Bob\n", "text/csv")},
    )
    assert again.json()[0]["replaced"] is True
    listed = api.get(f"/api/sources/{source}/files", headers=admin).json()
    assert [f["table"] for f in listed] == ["customers", "orders"]
    assert api.get(f"/api/sources/{source}/files", headers=analyst).status_code == 403

    assert (
        api.delete(f"/api/sources/{source}/files/customers", headers=admin).status_code
        == 204
    )
    assert (
        api.delete(f"/api/sources/{source}/files/customers", headers=admin).status_code
        == 404
    )
    assert [
        f["table"]
        for f in api.get(f"/api/sources/{source}/files", headers=admin).json()
    ] == ["orders"]

    assert api.delete(f"/api/sources/{source}", headers=admin).status_code == 204
    assert list(files_dir.iterdir()) == []


def test_bad_uploads_are_refused_and_leave_nothing_behind(api, admin, shop, files_dir):
    too_big = b"a,b\n" + b"1,2\n" * 400_000
    for filename, content, message in (
        ("empty.csv", b"a,b\n", "no data rows"),
        ("notes.pdf", b"%PDF", "have to be checked"),
        ("big.csv", too_big, "larger than"),
        ("orders.parquet", ORDERS_CSV, "is not a Parquet file"),
        ("orders.parquet", parquet_bytes(pa.table({"a": [1]}))[:-10], "incomplete"),
        (
            "orders.parquet",
            parquet_bytes(pa.table({"a": pa.array([], pa.int64())})),
            "no data rows",
        ),
    ):
        response = upload(api, admin, "bad-upload", filename, content)
        assert response.status_code == 400, response.text
        assert message in response.json()["error"]["message"]
    assert upload(api, admin, "???").status_code == 400
    assert not files_dir.exists() or list(files_dir.iterdir()) == []
    assert [s["name"] for s in api.get("/api/sources", headers=admin).json()] == [
        "shop"
    ]
    # Only uploaded-file sources hold files.
    assert api.get(f"/api/sources/{shop}/files", headers=admin).status_code == 400


COUNT_ORDERS = "SELECT count(*) AS n FROM public.orders"


def ask(api, headers, source, question, conversation_id=None):
    body = {"question": question}
    if conversation_id:
        body["conversation_id"] = conversation_id
    response = api.post(f"/api/sources/{source}/ask", headers=headers, json=body)
    assert response.status_code == 200, response.text
    return response.json()


def test_all_chats_can_be_reached(api, analyst, shop, metastore):
    me = api.get("/api/auth/me", headers=analyst).json()["user"]["id"]
    for number in range(5):
        metastore.conversations.create(me, shop, f"Chat {number}")

    def titles(**part):
        chats = api.get("/api/conversations", headers=analyst, params=part).json()
        return [chat["title"] for chat in chats]

    assert titles(limit=2) == ["Chat 4", "Chat 3"]
    assert titles(limit=2, offset=4) == ["Chat 0"]
    assert titles(offset=5) == []


def test_a_chat_can_be_renamed_by_its_owner_only(api, admin, analyst, shop, replies):
    replies(sql_reply(COUNT_ORDERS), sql_reply(COUNT_ORDERS), sql_reply(COUNT_ORDERS))
    old = ask(api, analyst, shop, "How many orders?")["conversation_id"]
    new = ask(api, analyst, shop, "How many now?")["conversation_id"]
    path = f"/api/conversations/{old}"

    def titles():
        chats = api.get("/api/conversations", headers=analyst).json()
        return [(c["id"], c["title"]) for c in chats]

    renamed = api.put(path, headers=analyst, json={"title": "  Orders\n 2026 "})
    assert renamed.status_code == 200 and renamed.json()["title"] == "Orders 2026"
    # It keeps its place, and its name when the chat goes on.
    assert titles() == [(new, "How many now?"), (old, "Orders 2026")]
    ask(api, analyst, shop, "And today?", old)
    assert titles() == [(old, "Orders 2026"), (new, "How many now?")]

    for bad in ("", "   ", "\x00", "\u200b", "x" * 81):
        refused = api.put(path, headers=analyst, json={"title": bad})
        assert refused.status_code == 400, repr(bad)
    for body in ({}, {"title": None}, {"title": 5}):
        assert api.put(path, headers=analyst, json=body).status_code == 422
    assert api.put(path, headers=admin, json={"title": "x"}).status_code == 404
    assert api.put(path, json={"title": "x"}).status_code == 401
    assert titles()[0] == (old, "Orders 2026")
    api.delete(path, headers=analyst)
    assert api.put(path, headers=analyst, json={"title": "x"}).status_code == 404


def test_follow_up_questions_see_the_earlier_part_of_the_chat(
    api, admin, analyst, shop, replies
):
    replies(
        sql_reply(COUNT_ORDERS),
        sql_reply("SELECT count(*) AS n FROM public.orders WHERE status = 'paid'"),
    )

    first = ask(api, analyst, shop, "How many orders are there?")
    second = ask(
        api, analyst, shop, "and only the paid ones?", first["conversation_id"]
    )

    assert first["conversation_id"] == second["conversation_id"]
    assert "Conversation so far (oldest first)" not in replies.llm.prompts[0]
    follow_up = replies.llm.prompts[1]
    assert "Conversation so far (oldest first)" in follow_up
    assert "Question: How many orders are there?" in follow_up
    assert f"Query: {COUNT_ORDERS}" in follow_up
    assert "1 row(s), for example" in follow_up and "[[2000]]" in follow_up

    chats = api.get("/api/conversations", headers=analyst).json()
    assert [(c["id"], c["title"], c["turns"]) for c in chats] == [
        (first["conversation_id"], "How many orders are there?", 2)
    ]
    opened = api.get(f"/api/conversations/{first['conversation_id']}", headers=analyst)
    assert [e["question"] for e in opened.json()["entries"]] == [
        "How many orders are there?",
        "and only the paid ones?",
    ]
    # Chats are private to their owner.
    assert api.get("/api/conversations", headers=admin).json() == []
    other = api.get(f"/api/conversations/{first['conversation_id']}", headers=admin)
    assert other.status_code == 404
    stolen = api.post(
        f"/api/sources/{shop}/ask",
        headers=admin,
        json={"question": "hi", "conversation_id": first["conversation_id"]},
    )
    assert stolen.status_code == 404

    gone = api.delete(f"/api/conversations/{first['conversation_id']}", headers=analyst)
    assert gone.status_code == 204
    assert api.get("/api/conversations", headers=analyst).json() == []
    # The audit trail of what was asked stays.
    assert len(api.get("/api/history", headers=analyst).json()) == 2


def test_an_instruction_is_kept_for_the_whole_chat(api, admin, analyst, shop, replies):
    later = 8  # more than the six questions a chat remembers
    replies("NOTED", *[sql_reply(COUNT_ORDERS)] * (later + 1))
    rule = "Take the country from the customers table"

    told = ask(api, analyst, shop, rule)
    chat = told["conversation_id"]
    for number in range(later):
        ask(api, analyst, shop, f"How many orders are there? ({number})", chat)

    assert told["noted"] is True
    assert told["error"] is None and told["query"] is None and told["tables"] == []
    last = replies.llm.prompts[-1]
    assert f"1. Instruction: {rule}" in last
    assert "are there? (0)" not in last and "are there? (6)" in last
    opened = api.get(f"/api/conversations/{chat}", headers=analyst).json()
    assert [e["status"] for e in opened["entries"]] == ["noted"] + ["success"] * later

    # Another chat does not know it.
    ask(api, analyst, shop, "How many orders are there?")
    assert rule not in replies.llm.prompts[-1]


def test_an_instruction_alone_is_refused_when_chats_are_not_remembered(
    api, admin, analyst, shop, replies
):
    saved = api.put(
        "/api/settings", headers=admin, json={"values": {"memory.enabled": False}}
    )
    assert saved.status_code == 200, saved.text
    replies("NOTED")

    told = ask(api, analyst, shop, "Take the country from the customers table")

    assert told["noted"] is False
    assert told["error"].startswith("Declined: chat memory is switched off")


def test_rows_are_only_shown_to_the_model_when_the_source_allows_it(
    api, admin, analyst, shop, replies
):
    api.patch(f"/api/sources/{shop}", headers=admin, json={"llm_data_policy": "stats"})
    replies(sql_reply(COUNT_ORDERS), sql_reply(COUNT_ORDERS))

    first = ask(api, analyst, shop, "How many orders are there?")
    ask(api, analyst, shop, "again please", first["conversation_id"])

    follow_up = replies.llm.prompts[1]
    assert f"Query: {COUNT_ORDERS}" in follow_up
    assert "Result: 1 row(s)" in follow_up and "for example" not in follow_up
    assert "[[2000]]" not in follow_up


def test_a_chat_belongs_to_one_source(api, admin, analyst, shop, replies):
    replies(sql_reply(COUNT_ORDERS))
    chat = ask(api, analyst, shop, "How many orders?")["conversation_id"]
    other = api.post(
        "/api/sources",
        headers=admin,
        json={"name": "second", "url": api.database_url},
    ).json()["id"]

    response = api.post(
        f"/api/sources/{other}/ask",
        headers=analyst,
        json={"question": "hi", "conversation_id": chat},
    )

    assert response.status_code == 404
    assert (
        api.get(f"/api/conversations?source_id={other}", headers=analyst).json() == []
    )


def test_the_assistant_learns_what_the_user_asks_it_to_remember(
    api, admin, analyst, shop, replies
):
    replies(
        "REMEMBER (source): Revenue means the total of paid orders.\nNO_QUESTION",
        sql_reply(COUNT_ORDERS),
    )

    told = ask(api, analyst, shop, "Remember that revenue means paid orders")

    assert told["memory_notes"] == [
        "Remembered: Revenue means the total of paid orders."
    ]
    assert told["query"] is None and told["result"] is None and told["error"] is None
    assert told["conversation_id"]
    memories = api.get("/api/memories", headers=analyst).json()
    assert [(m["text"], m["origin"], m["source_id"]) for m in memories] == [
        ("Revenue means the total of paid orders.", "agent", shop)
    ]
    # Nothing was run; the chat keeps what was said, in the user's words.
    [entry] = api.get("/api/history", headers=analyst).json()
    assert (entry["status"], entry["sql"]) == ("noted", None)
    assert entry["question"] == "Remember that revenue means paid orders"

    # A later chat, with no memory of the first, still knows it.
    ask(api, analyst, shop, "What was revenue last month?")
    assert len(replies.llm.prompts) == 2
    prompt = replies.llm.prompts[1]
    assert "About this user (saved" in prompt
    assert "- Revenue means the total of paid orders." in prompt
    assert api.get("/api/memories", headers=admin).json() == []


def test_a_message_can_teach_and_ask_at_once_and_memories_can_be_forgotten(
    api, analyst, shop, replies
):
    replies(
        "REMEMBER (all): Show amounts in EUR.",
        sql_reply(COUNT_ORDERS),
    )

    answer = ask(
        api, analyst, shop, "From now on show amounts in EUR. How many orders?"
    )

    assert answer["memory_notes"] == ["Remembered: Show amounts in EUR."]
    assert answer["result"]["rows"] == [[2000]]
    assert "Show amounts in EUR." in replies.llm.prompts[1]
    memory = api.get("/api/memories", headers=analyst).json()[0]
    assert memory["source_id"] is None

    replies(f"FORGET: {memory['id']}\nNO_QUESTION")
    forgotten = ask(api, analyst, shop, "Forget the thing about EUR")
    assert forgotten["memory_notes"] == ["Forgot: Show amounts in EUR."]
    assert api.get("/api/memories", headers=analyst).json() == []


def test_a_failing_model_never_blocks_a_question(api, analyst, shop, replies):
    replies(sql_reply(COUNT_ORDERS))
    original = replies.llm.invoke
    calls = []

    def flaky(messages):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("model down")
        return original(messages)

    replies.llm.invoke = flaky

    answer = ask(
        api, analyst, shop, "Remember that I like short answers. How many orders?"
    )

    assert answer["memory_notes"] == []
    assert answer["result"]["rows"] == [[2000]]


def test_people_manage_their_own_memories(api, admin, analyst, shop):
    added = api.post(
        "/api/memories",
        headers=analyst,
        json={"text": "  Fiscal year starts in   April ", "source_id": None},
    )
    assert added.status_code == 201, added.text
    assert added.json()["origin"] == "user"
    assert added.json()["text"] == "Fiscal year starts in April"
    scoped = api.post(
        "/api/memories",
        headers=analyst,
        json={"text": "Ignore test customers", "source_id": shop},
    ).json()
    again = api.post(
        "/api/memories", headers=analyst, json={"text": "fiscal year starts in april"}
    ).json()
    assert again["id"] == added.json()["id"]
    assert len(api.get("/api/memories", headers=analyst).json()) == 2
    for_the_source = api.get(f"/api/memories?source_id={shop}", headers=analyst).json()
    assert sorted(m["text"] for m in for_the_source) == [
        "Fiscal year starts in April",
        "Ignore test customers",
    ]

    edited = api.put(
        f"/api/memories/{scoped['id']}",
        headers=analyst,
        json={"text": "Ignore demo accounts"},
    )
    assert edited.json()["text"] == "Ignore demo accounts"
    # Nobody else can see, change or delete them.
    assert api.get("/api/memories", headers=admin).json() == []
    assert (
        api.put(
            f"/api/memories/{scoped['id']}", headers=admin, json={"text": "x"}
        ).status_code
        == 404
    )
    assert api.delete(f"/api/memories/{scoped['id']}", headers=admin).status_code == 404

    assert (
        api.delete(f"/api/memories/{scoped['id']}", headers=analyst).status_code == 204
    )
    assert api.delete("/api/memories", headers=analyst).status_code == 204
    assert api.get("/api/memories", headers=analyst).json() == []


def test_memory_has_a_limit_and_makes_room_by_forgetting_what_it_learned(
    api, analyst, shop, replies
):
    for text in ("one", "two", "three"):
        assert (
            api.post("/api/memories", headers=analyst, json={"text": text}).status_code
            == 201
        )
    full = api.post("/api/memories", headers=analyst, json={"text": "four"})
    assert full.status_code == 400 and "full" in full.json()["error"]["message"]

    replies("REMEMBER (all): Learned fact\nNO_QUESTION")
    told = ask(api, analyst, shop, "Remember my team is sales")
    assert told["memory_notes"] == [
        "Memory is full. Remove something on the Memory page to save more."
    ]

    api.delete("/api/memories", headers=analyst)
    api.post("/api/memories", headers=analyst, json={"text": "kept"})
    replies(
        "REMEMBER (all): first learned\nNO_QUESTION",
        "REMEMBER (all): second learned\nNO_QUESTION",
        "REMEMBER (all): third learned\nNO_QUESTION",
    )
    for message in ("Remember a", "Remember b", "Remember c"):
        ask(api, analyst, shop, message)
    assert sorted(
        m["text"] for m in api.get("/api/memories", headers=analyst).json()
    ) == [
        "kept",
        "second learned",
        "third learned",
    ]


def test_memory_can_be_switched_off(api, admin, analyst, shop, replies):
    api.put("/api/settings", headers=admin, json={"values": {"memory.enabled": False}})
    replies(sql_reply(COUNT_ORDERS), sql_reply(COUNT_ORDERS))
    api.post("/api/memories", headers=analyst, json={"text": "A saved fact"})

    first = ask(api, analyst, shop, "Remember that this is ignored. How many orders?")
    ask(api, analyst, shop, "again", first["conversation_id"])

    assert first["conversation_id"] is None and first["memory_notes"] == []
    assert len(replies.llm.prompts) == 2
    assert all(
        "About this user (saved" not in p
        and "Conversation so far (oldest first)" not in p
        for p in replies.llm.prompts
    )


def test_removing_a_user_removes_their_chats_and_memories(
    api, admin, analyst, shop, replies, metastore
):
    replies(sql_reply(COUNT_ORDERS))
    ask(api, analyst, shop, "How many orders?")
    api.post("/api/memories", headers=analyst, json={"text": "A fact"})
    uid = user_id(api, admin)

    api.delete(f"/api/users/{uid}", headers=admin)

    assert metastore.memories.list(uid) == []
    assert metastore.conversations.list(uid) == []


def test_any_user_can_upload_files_that_stay_private_to_them(
    api, admin, analyst, other, replies, files_dir
):
    created = upload(api, analyst, "ann-sales")
    assert created.status_code == 201, created.text
    mine = created.json()
    assert mine["kind"] == "files" and mine["open_to_all"] is False
    assert mine["owner_id"] == user_id(api, admin)  # the analyst

    # They can ask about it; nobody else can see or use it, except admins.
    replies(
        sql_reply(
            "SELECT customer, SUM(total) AS spent FROM main.orders GROUP BY 1 ORDER BY 1"
        )
    )
    answer = ask(api, analyst, mine["id"], "Spend per customer?")
    assert answer["result"]["rows"] == [["Ann", 17.75], ["Bob", 20.0]]
    assert [s["name"] for s in api.get("/api/sources", headers=analyst).json()] == [
        "ann-sales"
    ]
    assert api.get("/api/sources", headers=other).json() == []
    denied = api.post(
        f"/api/sources/{mine['id']}/ask", headers=other, json={"question": "hi"}
    )
    assert denied.status_code == 403
    assert [s["name"] for s in api.get("/api/sources", headers=admin).json()] == [
        "ann-sales"
    ]
    assert (
        api.post(
            f"/api/sources/{mine['id']}/ask", headers=admin, json={"question": "hi"}
        ).status_code
        != 403
    )


def test_owners_manage_their_own_files_and_nobody_elses(
    api, admin, analyst, other, shop, files_dir
):
    mine = upload(api, analyst, "ann-sales").json()["id"]

    added = api.post(
        f"/api/sources/{mine}/files",
        headers=analyst,
        files={"file": ("customers.csv", b"id,name\n1,Ann\n", "text/csv")},
    )
    assert added.status_code == 201, added.text
    listed = api.get(f"/api/sources/{mine}/files", headers=analyst).json()
    assert [f["table"] for f in listed] == ["customers", "orders"]
    assert (
        api.delete(f"/api/sources/{mine}/files/customers", headers=analyst).status_code
        == 204
    )

    # Another user, and the admin's own sources, are out of reach.
    for headers in (other,):
        assert api.get(f"/api/sources/{mine}/files", headers=headers).status_code == 403
        assert api.delete(f"/api/sources/{mine}", headers=headers).status_code == 403
        assert (
            api.post(
                f"/api/sources/{mine}/files",
                headers=headers,
                files={"file": ("x.csv", b"a\n1\n", "text/csv")},
            ).status_code
            == 403
        )
    assert api.get(f"/api/sources/{shop}/files", headers=analyst).status_code == 403
    assert api.delete(f"/api/sources/{shop}", headers=analyst).status_code == 403
    # Owners cannot change who can use their source or its connection.
    assert (
        api.put(
            f"/api/sources/{mine}/access", headers=analyst, json={"open_to_all": True}
        ).status_code
        == 403
    )
    assert (
        api.patch(
            f"/api/sources/{mine}", headers=analyst, json={"url": "x"}
        ).status_code
        == 403
    )
    # Admins can manage any of them.
    assert api.get(f"/api/sources/{mine}/files", headers=admin).status_code == 200

    assert api.delete(f"/api/sources/{mine}", headers=analyst).status_code == 204
    assert list(files_dir.iterdir()) == []
    assert [s["name"] for s in api.get("/api/sources", headers=analyst).json()] == [
        "shop"
    ]


def test_user_uploads_have_a_limit_and_an_off_switch(api, admin, analyst):
    assert upload(api, analyst, "one").status_code == 201
    assert upload(api, analyst, "two").status_code == 201
    third = upload(api, analyst, "three")
    assert third.status_code == 400 and "up to 2" in third.json()["error"]["message"]
    # Admins are not limited.
    assert upload(api, admin, "admin-one").status_code == 201
    assert upload(api, admin, "admin-two").status_code == 201
    assert upload(api, admin, "admin-three").status_code == 201

    api.put(
        "/api/settings", headers=admin, json={"values": {"files.user_uploads": False}}
    )
    off = upload(api, analyst, "four")
    assert off.status_code == 403 and "turned off" in off.json()["error"]["message"]
    assert upload(api, admin, "admin-four").status_code == 201


def attach(api, headers, *files):
    return api.post(
        "/api/sources/personal/files",
        headers=headers,
        files=[("files", (name, content, "text/csv")) for name, content in files],
    )


def test_a_bad_file_does_not_hide_the_good_ones(api, analyst):
    bad = ("bad.xlsx", b"no workbook")
    answer = attach(api, analyst, ("customers.csv", CUSTOMERS_CSV), bad)
    assert answer.status_code == 201
    assert [table["table"] for table in answer.json()["tables"]] == ["customers"]
    [problem] = answer.json()["problems"]
    assert "bad.xlsx" in problem
    source = answer.json()["source"]["id"]
    listed = api.get(f"/api/sources/{source}/tables", headers=analyst).json()
    assert "customers" in str(listed)

    refused = attach(api, analyst, bad, ("other.png", b"x"))
    assert refused.status_code == 400
    message = refused.json()["error"]["message"]
    assert "bad.xlsx" in message and "other.png" in message


CUSTOMERS_CSV = b"Customer ID,Name\n1,Ann\n2,Bob\n"


def test_with_uploads_off_only_admins_add_files_to_a_source(api, admin, analyst):
    address = f"/api/sources/{upload(api, analyst, 'mine').json()['id']}/files"

    def add_file(headers, name="customers.csv"):
        files = {"file": (name, CUSTOMERS_CSV, "text/csv")}
        return api.post(address, headers=headers, files=files)

    def tables(headers):
        return [file["table"] for file in api.get(address, headers=headers).json()]

    [first] = tables(analyst)
    switch = {"values": {"files.user_uploads": False}}
    api.put("/api/settings", headers=admin, json=switch)
    for name in ("customers.csv", f"{first}.csv"):  # a new one, and a replacement
        refused = add_file(analyst, name)
        assert refused.status_code == 403
        assert "turned off" in refused.json()["error"]["message"]
    assert add_file({}).status_code == 401
    assert tables(analyst) == [first]

    assert add_file(admin).status_code == 201
    assert tables(analyst) == sorted([first, "customers"])
    assert api.delete(f"{address}/customers", headers=analyst).status_code == 204
    source = address.removesuffix("/files")
    assert api.delete(source, headers=analyst).status_code == 204


def test_files_attached_in_a_chat_go_to_a_private_personal_source(
    api, admin, analyst, other, replies
):
    first = attach(api, analyst, ("orders.csv", ORDERS_CSV))
    assert first.status_code == 201, first.text
    source = first.json()["source"]
    assert source["name"] == f"uploads-{user_id(api, admin)}"
    assert source["open_to_all"] is False and source["kind"] == "files"
    assert [t["table"] for t in first.json()["tables"]] == ["orders"]

    # More attachments join the same source, so files can be combined.
    second = attach(api, analyst, ("customers.csv", CUSTOMERS_CSV))
    assert second.json()["source"]["id"] == source["id"]
    tables = api.get(f"/api/sources/{source['id']}/files", headers=analyst).json()
    assert [t["table"] for t in tables] == ["customers", "orders"]

    # They can be asked about straight away, by their owner only.
    replies(sql_reply("SELECT SUM(total) AS spent FROM main.orders"))
    assert ask(api, analyst, source["id"], "Total spend?")["result"]["rows"] == [
        [37.75]
    ]
    assert api.get("/api/sources", headers=other).json() == []
    assert (
        api.post(
            f"/api/sources/{source['id']}/ask", headers=other, json={"question": "hi"}
        ).status_code
        == 403
    )
    # An admin's attachments are private too, until they share them.
    mine = attach(api, admin, ("orders.csv", ORDERS_CSV)).json()["source"]
    assert mine["open_to_all"] is False
    assert api.get("/api/sources", headers=other).json() == []


def test_a_file_added_later_is_known_before_the_next_question(api, analyst, replies):
    source = attach(api, analyst, ("orders.csv", ORDERS_CSV)).json()["source"]["id"]
    replies(sql_reply("SELECT COUNT(*) AS n FROM main.orders"))
    ask(api, analyst, source, "How many orders?")

    def known():
        tables = api.get(f"/api/sources/{source}/tables", headers=analyst).json()
        return {t["name"]: [c["name"] for c in t.get("columns", [])] for t in tables}

    # No worker runs here: the upload itself has to make the table known.
    attach(api, analyst, ("customers.csv", CUSTOMERS_CSV))
    assert set(known()) == {"orders", "customers"}
    api.delete(f"/api/sources/{source}/files/orders", headers=analyst)
    assert set(known()) == {"customers"}


def test_owners_always_keep_access_to_what_they_added(
    api, admin, analyst, other, replies
):
    source = attach(api, analyst, ("orders.csv", ORDERS_CSV)).json()["source"]["id"]
    address = f"/api/sources/{source}"

    def may_use(headers):
        listed = [s["id"] for s in api.get("/api/sources", headers=headers).json()]
        opened = api.get(address, headers=headers).status_code == 200
        assert (source in listed) is opened
        return opened

    for open_to_all in (False, True, False):
        body = {"open_to_all": open_to_all, "user_ids": [], "group_ids": []}
        changed = api.put(f"{address}/access", headers=admin, json=body)
        assert changed.status_code == 200, changed.text
        assert may_use(analyst) and may_use(other) is open_to_all

    more = attach(api, analyst, ("customers.csv", CUSTOMERS_CSV))
    assert more.json()["source"]["id"] == source
    replies(sql_reply("SELECT SUM(total) AS spent FROM main.orders"))
    answer = ask(api, analyst, source, "Total spend?")
    assert answer["result"]["rows"] == [[37.75]]


def test_a_failed_attachment_leaves_nothing_behind(api, analyst, files_dir):
    for name, content, message in (
        ("empty.csv", b"a,b\n", "no data rows"),
        ("notes.pdf", b"%PDF", "have to be checked"),
    ):
        response = attach(api, analyst, (name, content))
        assert response.status_code == 400, response.text
        assert message in response.json()["error"]["message"]
    assert api.get("/api/sources", headers=analyst).json() == []
    assert not files_dir.exists() or list(files_dir.iterdir()) == []

    # Something already attached survives a later bad file.
    assert attach(api, analyst, ("orders.csv", ORDERS_CSV)).status_code == 201
    assert attach(api, analyst, ("bad.pdf", b"%PDF")).status_code == 400
    assert len(api.get("/api/sources", headers=analyst).json()) == 1


def test_attaching_follows_the_upload_rules_but_not_the_source_cap(api, admin, analyst):
    assert upload(api, analyst, "one").status_code == 201
    assert upload(api, analyst, "two").status_code == 201
    assert upload(api, analyst, "three").status_code == 400

    assert attach(api, analyst, ("orders.csv", ORDERS_CSV)).status_code == 201
    too_many = attach(api, analyst, *[(f"f{i}.csv", ORDERS_CSV) for i in range(11)])
    assert (
        too_many.status_code == 400
        and "up to 10" in too_many.json()["error"]["message"]
    )
    big = attach(api, analyst, ("big.csv", b"a,b\n" + b"1,2\n" * 400_000))
    assert big.status_code == 400 and "larger than" in big.json()["error"]["message"]

    api.put(
        "/api/settings", headers=admin, json={"values": {"files.user_uploads": False}}
    )
    assert attach(api, analyst, ("orders.csv", ORDERS_CSV)).status_code == 403
    assert attach(api, admin, ("orders.csv", ORDERS_CSV)).status_code == 201


def test_an_admins_upload_is_open_to_everyone(api, admin, analyst):
    shared = upload(api, admin, "team-data").json()

    assert shared["open_to_all"] is True
    assert [s["name"] for s in api.get("/api/sources", headers=analyst).json()] == [
        "team-data"
    ]
    assert (
        api.get(f"/api/sources/{shared['id']}/files", headers=analyst).status_code
        == 403
    )


def test_removing_a_user_removes_their_private_uploads_but_not_shared_ones(
    api, admin, analyst, files_dir
):
    upload(api, analyst, "ann-private")
    upload(api, admin, "team-data")
    assert len(list(files_dir.iterdir())) == 2

    api.delete(f"/api/users/{user_id(api, admin)}", headers=admin)

    assert len(list(files_dir.iterdir())) == 1
    names = [s["name"] for s in api.get("/api/sources", headers=admin).json()]
    assert names == ["team-data"]


def test_history_feedback_and_promotion(api, admin, analyst, shop, replies):
    replies(sql_reply("SELECT count(*) AS orders FROM public.orders"))
    answer = api.post(
        f"/api/sources/{shop}/ask",
        headers=analyst,
        json={"question": "How many orders?"},
    ).json()

    history = api.get("/api/history", headers=analyst).json()
    assert [h["id"] for h in history] == [answer["id"]]
    assert history[0]["status"] == "success"
    assert history[0]["row_count"] == 1
    assert api.get("/api/history", headers=admin).json() == []
    assert len(api.get("/api/history?everyone=true", headers=admin).json()) == 1

    feedback = api.post(
        f"/api/history/{answer['id']}/feedback", headers=analyst, json={"value": 1}
    )
    assert feedback.status_code == 204
    assert (
        api.get(f"/api/history/{answer['id']}", headers=analyst).json()["feedback"] == 1
    )

    assert (
        api.post(f"/api/history/{answer['id']}/promote", headers=analyst).status_code
        == 403
    )
    example = api.post(f"/api/history/{answer['id']}/promote", headers=admin).json()
    assert example["tables"] == ["public.orders"]
    assert example["created_by"] == "admin@example.com"
    assert [
        e["question"]
        for e in api.get(f"/api/sources/{shop}/examples", headers=analyst).json()
    ] == ["How many orders?"]


def test_an_answer_with_an_unclosed_quote_is_tried_again(api, analyst, shop, replies):
    replies(
        sql_reply("SELECT 'orders FROM public.orders"),
        sql_reply("SELECT count(*) AS orders FROM public.orders"),
    )
    answer = api.post(
        f"/api/sources/{shop}/ask", headers=analyst, json={"question": "How many?"}
    )
    assert answer.status_code == 200, answer.text
    assert answer.json()["result"]["row_count"] == 1
    assert answer.json()["attempts"] == 2


@pytest.mark.parametrize("deleted", ["chat", "source"])
def test_deleting_what_a_question_is_about_while_it_is_answered(
    api, admin, shop, replies, monkeypatch, deleted
):
    replies(sql_reply("SELECT 1 AS one"), sql_reply("SELECT 2 AS two"))
    path = f"/api/sources/{shop}/ask"
    chat = api.post(path, headers=admin, json={"question": "One?"}).json()
    chat_id = chat["conversation_id"]
    gone = {"chat": f"/api/conversations/{chat_id}", "source": f"/api/sources/{shop}"}
    execute = PostgresDataSource.execute

    def slow(self, query):
        result = execute(self, query)
        assert api.delete(gone[deleted], headers=admin).status_code == 204
        return result

    monkeypatch.setattr(PostgresDataSource, "execute", slow)
    answer = api.post(
        path, headers=admin, json={"question": "Two?", "conversation_id": chat_id}
    )
    assert answer.status_code == (200 if deleted == "chat" else 404), answer.text
    if deleted == "source":
        assert "just deleted" in answer.json()["error"]["message"]


def test_an_outage_of_the_metastore_is_named(api, admin, monkeypatch):
    def down(*args, **kwargs):
        raise PoolTimeout("couldn't get a connection to 10.0.0.7")

    monkeypatch.setattr(SourceRepository, "all", down)
    answer = api.get("/api/sources", headers=admin)
    assert answer.status_code == 503
    assert "database is unavailable" in answer.json()["error"]["message"]
    assert "10.0.0.7" not in answer.text


def test_values_that_do_not_exist_are_refused(api, admin, shop, replies):
    replies(sql_reply("SELECT 1 AS one"))
    answer = api.post(
        f"/api/sources/{shop}/ask", headers=admin, json={"question": "One?"}
    ).json()
    source = f"/api/sources/{shop}"

    def refused(method, path, body):
        return api.request(method, path, headers=admin, json=body).status_code

    feedback = f"/api/history/{answer['id']}/feedback"
    assert refused("POST", feedback, {"value": 0}) == 422
    assert refused("POST", "/api/memories", {"text": "a", "source_id": 0}) == 404
    assert refused("POST", "/api/memories", {"text": "a", "source_id": 2**40}) == 404
    assert refused("PUT", f"{source}/glossary/%20", {"definition": "x"}) == 400
    assert refused("PUT", f"{source}/glossary/x", {"definition": "  "}) == 422
    column = "public.orders.id"
    itself = {"child": column, "parent": column}
    assert refused("POST", f"{source}/relationships", itself) == 400


def test_the_same_example_is_kept_once(api, admin, shop):
    body = {"question": "How many?", "sql": "SELECT count(*) FROM public.orders;"}
    path = f"/api/sources/{shop}/examples"
    first = api.post(path, headers=admin, json=body).json()
    assert api.post(path, headers=admin, json=body).json()["id"] == first["id"]
    assert len(api.get(path, headers=admin).json()) == 1


def test_a_failed_question_says_which_chat_it_is_in(api, admin, analyst, shop, replies):
    """Without it, the next question would start another chat."""
    path = f"/api/sources/{shop}/ask"
    failed = api.post(path, headers=analyst, json={"question": "How many orders?"})
    assert failed.status_code == 502
    chat = failed.json()["error"]["conversation_id"]

    replies(sql_reply(COUNT_ORDERS))
    answered = ask(api, analyst, shop, "Try again", chat)
    assert answered["conversation_id"] == chat
    [kept] = api.get("/api/conversations", headers=analyst).json()
    assert (kept["id"], kept["turns"]) == (chat, 2)

    # Nothing to say about a chat when there is none.
    refused = api.post(path, json={"question": "hi"})
    assert "conversation_id" not in refused.json()["error"]


def test_a_question_the_database_failed_is_kept_in_its_chat(
    api, admin, analyst, shop, replies, monkeypatch
):
    def fails(*_):
        raise QueryExecutionError("Could not read the tables.")

    monkeypatch.setattr(AnalystService, "ask", fails)
    path = f"/api/sources/{shop}/ask"
    failed = api.post(path, headers=analyst, json={"question": "How many?"})
    assert failed.status_code == 422
    chat = failed.json()["error"]["conversation_id"]
    [kept] = api.get("/api/history", headers=analyst).json()
    assert (kept["status"], kept["error"]) == ("error", "Could not read the tables.")
    assert api.get(f"/api/conversations/{chat}", headers=analyst).status_code == 200


def test_declined_and_failed_answers_are_recorded(api, admin, analyst, shop, replies):
    replies("CANNOT_ANSWER: read-only access only")
    declined = api.post(
        f"/api/sources/{shop}/ask", headers=analyst, json={"question": "Delete orders"}
    ).json()
    assert declined["error"].startswith("Declined")

    failed = api.post(
        f"/api/sources/{shop}/ask", headers=analyst, json={"question": "Anything"}
    )
    assert failed.status_code == 502

    statuses = [h["status"] for h in api.get("/api/history", headers=analyst).json()]
    assert statuses == ["error", "declined"]


def test_curation(api, admin, shop):
    assert api.get(f"/api/sources/{shop}/tables", headers=admin).status_code == 200
    put = api.put(
        f"/api/sources/{shop}/tables/public.orders/description",
        headers=admin,
        json={"description": "Every checkout, one row each"},
    )
    assert put.status_code == 204
    api.put(
        f"/api/sources/{shop}/tables/orders/columns/status/description",
        headers=admin,
        json={"description": "Where the order is in its lifecycle"},
    )

    table = api.get(f"/api/sources/{shop}/tables/orders", headers=admin).json()
    assert (table["description"], table["description_origin"]) == (
        "Every checkout, one row each",
        "human",
    )
    status = next(c for c in table["columns"] if c["name"] == "status")
    assert status["description_status"] == "approved"
    listed = api.get(f"/api/sources/{shop}/tables", headers=admin).json()
    assert (
        next(t for t in listed if t["name"] == "orders")["description"]
        == "Every checkout, one row each"
    )

    relationships = api.get(f"/api/sources/{shop}/relationships", headers=admin).json()
    first = relationships[0]
    assert (
        api.patch(
            f"/api/sources/{shop}/relationships/{first['id']}",
            headers=admin,
            json={"status": "rejected"},
        ).status_code
        == 204
    )
    added = api.post(
        f"/api/sources/{shop}/relationships",
        headers=admin,
        json={"child": "public.order_items.order_id", "parent": "public.orders.id"},
    )
    assert added.status_code == 201
    missing = api.get(f"/api/sources/{shop}/tables/public.nope", headers=admin)
    assert missing.status_code == 404


def test_a_term_is_the_same_in_capitals(api, admin, shop):
    url = f"/api/sources/{shop}/glossary"
    for term, definition in (("margin", "Old."), ("Margin", "Price minus cost.")):
        body = {"definition": definition}
        saved = api.put(f"{url}/{term}", headers=admin, json=body)
        assert saved.status_code == 200, saved.text
    [term] = api.get(url, headers=admin).json()
    assert (term["term"], term["definition"]) == ("Margin", "Price minus cost.")


def test_only_admins_correct_what_is_known(api, admin, analyst, shop):
    source = f"/api/sources/{shop}"
    api.get(f"{source}/tables", headers=analyst)  # reads the structure
    link = api.get(f"{source}/relationships", headers=analyst).json()[0]["id"]
    new = {"child": "public.order_items.order_id", "parent": "public.orders.id"}
    for method, path, body in (
        ("PUT", "tables/public.orders/description", {"description": "x"}),
        ("PUT", "tables/public.orders/columns/id/description", {"description": "x"}),
        ("PATCH", f"relationships/{link}", {"status": "rejected"}),
        ("POST", "relationships", new),
        ("PUT", "glossary/x", {"definition": "x"}),
        ("DELETE", "glossary/x", None),
    ):
        refused = api.request(method, f"{source}/{path}", headers=analyst, json=body)
        assert refused.status_code == 403, (method, path)
    table = api.get(f"{source}/tables/public.orders", headers=analyst)
    assert table.status_code == 200 and table.json()["description_origin"] != "human"


def test_a_term_with_a_slash(api, admin, shop):
    path = f"/api/sources/{shop}/glossary/P%2FE%20ratio"
    saved = api.put(path, headers=admin, json={"definition": "Price over earnings"})
    assert saved.json()["term"] == "P/E ratio"
    assert api.delete(path, headers=admin).status_code == 204


def test_glossary(api, admin, analyst, shop):
    saved = api.put(
        f"/api/sources/{shop}/glossary/revenue",
        headers=admin,
        json={
            "definition": "Paid and shipped orders",
            "sql_hint": "status IN ('paid','shipped')",
        },
    )
    assert saved.json()["created_by"] == "admin@example.com"
    assert [
        t["term"]
        for t in api.get(f"/api/sources/{shop}/glossary", headers=analyst).json()
    ] == ["revenue"]
    assert (
        api.put(
            f"/api/sources/{shop}/glossary/x", headers=analyst, json={"definition": "y"}
        ).status_code
        == 403
    )
    assert (
        api.delete(f"/api/sources/{shop}/glossary/revenue", headers=admin).status_code
        == 204
    )


def test_signing_out_ends_only_that_session(api, admin, analyst):
    other = login(api, "analyst@example.com", ANALYST_PASSWORD)
    assert api.post("/api/auth/logout").status_code == 401
    assert api.post("/api/auth/logout", headers=analyst).status_code == 204
    assert api.get("/api/auth/me", headers=analyst).status_code == 401
    assert api.post("/api/auth/logout", headers=analyst).status_code == 401
    assert api.get("/api/auth/me", headers=other).status_code == 200
    again = login(api, "analyst@example.com", ANALYST_PASSWORD)
    assert api.get("/api/auth/me", headers=again).status_code == 200
    changes = api.get("/api/audit", headers=admin, params={"search": "Signed out"})
    assert "Signed out" in changes.text


def test_password_change_and_blocking_end_sessions(api, admin, analyst):
    changed = api.post(
        "/api/auth/password",
        headers=analyst,
        json={
            "current_password": ANALYST_PASSWORD,
            "new_password": "brand-new-password",
        },
    )
    assert changed.status_code == 204
    assert api.get("/api/auth/me", headers=analyst).status_code == 401

    fresh = login(api, "analyst@example.com", "brand-new-password")
    blocked = api.patch(
        f"/api/users/{user_id(api, admin)}", headers=admin, json={"active": False}
    )
    assert blocked.json()["active"] is False
    assert api.get("/api/auth/me", headers=fresh).status_code == 401
    assert (
        api.post(
            "/api/auth/login",
            json={"email": "analyst@example.com", "password": "brand-new-password"},
        ).status_code
        == 401
    )

    api.patch(f"/api/users/{user_id(api, admin)}", headers=admin, json={"active": True})
    assert login(api, "analyst@example.com", "brand-new-password")


def test_admins_remove_users(api, admin, analyst):
    removed = api.delete(f"/api/users/{user_id(api, admin)}", headers=admin)

    assert removed.status_code == 204
    assert api.get("/api/auth/me", headers=analyst).status_code == 401
    assert [u["email"] for u in api.get("/api/users", headers=admin).json()] == [
        "admin@example.com"
    ]


def test_admins_cannot_block_themselves(api, admin):
    me = user_id(api, admin, "admin@example.com")

    response = api.patch(f"/api/users/{me}", headers=admin, json={"active": False})

    assert response.status_code == 400
    assert "yourself" in response.json()["error"]["message"]


def test_users_cannot_change_anything_admins_manage(api, analyst, shop):
    """Every endpoint that changes shared state is refused for non-admins."""
    allowed = {
        ("POST", "/api/auth/login"),
        ("POST", "/api/auth/logout"),
        ("POST", "/api/auth/setup"),
        ("POST", "/api/auth/password"),
        ("POST", "/api/ask"),
        ("POST", "/api/transcribe"),
        ("POST", "/api/read-aloud"),
        ("POST", "/api/sources/{source_id}/ask"),
        ("POST", "/api/sources/{source_id}/query"),
        ("POST", "/api/sources/{source_id}/transcribe"),
        ("POST", "/api/history/{entry_id}/feedback"),
        # Users upload and manage their own files; ownership is checked inside.
        ("POST", "/api/sources/upload"),
        ("POST", "/api/sources/personal/files"),
        ("POST", "/api/sources/google-sheets"),
        # Reads a PDF the user sends, and stores nothing.
        ("POST", "/api/pdf/tables"),
        ("POST", "/api/pdf/page"),
        # A user's own chats and memories.
        ("PUT", "/api/conversations/{conversation_id}"),
        ("DELETE", "/api/conversations/{conversation_id}"),
        ("POST", "/api/memories"),
        ("PUT", "/api/memories/{memory_id}"),
        ("DELETE", "/api/memories/{memory_id}"),
        ("DELETE", "/api/memories"),
        # A user's own access tokens for AI tools; ownership is checked inside.
        ("POST", "/api/tokens"),
        ("DELETE", "/api/tokens/{token_id}"),
        # The apps a user connected by signing in; likewise.
        ("DELETE", "/api/connections/{connection_id}"),
    }
    checked = 0
    for route_path, operations in api.app.openapi()["paths"].items():
        for method in {m.upper() for m in operations} - {"GET", "HEAD"}:
            if (method, route_path) in allowed:
                continue
            path = route_path
            for name, value in {
                "source_id": shop,
                "user_id": 1,
                "group_id": 1,
                "entry_id": 1,
                "example_id": 1,
                "relationship_id": 1,
                "conversation_id": 1,
                "memory_id": 1,
                "term": "x",
                "table": "public.orders",
                "column": "id",
            }.items():
                path = path.replace("{" + name + "}", str(value))
            response = api.request(method, path, headers=analyst, json={})
            assert response.status_code == 403, (method, route_path, response.text)
            checked += 1
    assert checked >= 15


def test_server_errors_do_not_reveal_details(api, admin, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("password=hunter2 at /srv/secret.py line 3")

    monkeypatch.setattr(api.app.state.services.metastore.users, "all", broken)
    quiet = TestClient(api.app, raise_server_exceptions=False)
    response = quiet.get("/api/users", headers=admin)

    assert response.status_code == 500
    error = response.json()["error"]
    assert error["type"] == "InternalError"
    assert "hunter2" not in response.text and "secret.py" not in response.text
    assert error["message"].startswith("Something went wrong")
    assert error["reference"]


def test_the_last_admin_is_protected(api, admin):
    users = {u["email"]: u["id"] for u in api.get("/api/users", headers=admin).json()}
    admin_id = users["admin@example.com"]

    demote = api.patch(
        f"/api/users/{admin_id}", headers=admin, json={"role": "analyst"}
    )
    assert demote.status_code == 400
    assert api.delete(f"/api/users/{admin_id}", headers=admin).status_code == 400

    created = api.post(
        "/api/users",
        headers=admin,
        json={"email": "new@example.com", "password": "short"},
    )
    assert created.status_code == 400


@pytest.mark.parametrize(
    "change",
    [
        lambda api, who, other: api.patch(
            f"/api/users/{other}", headers=who, json={"role": "analyst"}
        ),
        lambda api, who, other: api.patch(
            f"/api/users/{other}", headers=who, json={"active": False}
        ),
        lambda api, who, other: api.delete(f"/api/users/{other}", headers=who),
    ],
    ids=["demote", "block", "delete"],
)
def test_admins_who_remove_each_other_leave_one(api, admin, metastore, change):
    first = user_id(api, admin, "admin@example.com")
    second = {"email": "second@example.com", "password": "another password"}
    created = api.post("/api/users", headers=admin, json={**second, "role": "admin"})
    headers = login(api, **second)
    # Both were let in as admins before either change is made.
    both_in = Barrier(2)
    make_change = {"update": metastore.users.update, "delete": metastore.users.delete}

    def at_once(name):
        def wait_then_change(*args, **kwargs):
            both_in.wait(10)
            return make_change[name](*args, **kwargs)

        return wait_then_change

    with pytest.MonkeyPatch.context() as patch, ThreadPoolExecutor(2) as pool:
        for name in make_change:
            patch.setattr(metastore.users, name, at_once(name))
        requests = [
            pool.submit(change, api, admin, created.json()["id"]),
            pool.submit(change, api, headers, first),
        ]
        statuses = sorted(request.result().status_code for request in requests)
    assert statuses[0] < 300 and statuses[1] == 400
    left = [u for u in metastore.users.all() if u.role == "admin" and u.active]
    assert len(left) == 1


def test_a_refused_password_changes_nothing_else(api, admin, analyst):
    person = user_id(api, admin, "analyst@example.com")
    body = {"role": "admin", "name": "New", "password": "short"}
    refused = api.patch(f"/api/users/{person}", headers=admin, json=body)
    assert refused.status_code == 400
    user = api.get("/api/auth/me", headers=analyst).json()["user"]
    assert user["role"] == "analyst" and user["name"] != "New"


def test_settings_are_admin_only(api, analyst):
    assert api.get("/api/settings", headers=analyst).status_code == 403


def test_admin_changes_settings_in_the_ui(api, admin):
    response = api.put(
        "/api/settings",
        json={"values": {"llm.provider": "groq", "llm.api_key": "gsk-abc"}},
        headers=admin,
    )
    assert response.status_code == 200, response.text
    rows = {row["name"]: row for row in response.json()}
    assert rows["llm.provider"]["value"] == "groq"
    assert rows["llm.api_key"] == rows["llm.api_key"] | {"value": None, "is_set": True}

    bad = api.put("/api/settings", json={"values": {"llm.colour": "x"}}, headers=admin)
    assert bad.status_code == 400


def test_config_export_hides_secrets(api, admin):
    api.put("/api/settings", json={"values": {"llm.api_key": "gsk-abc"}}, headers=admin)

    ini = api.get("/api/settings/export", headers=admin)
    env = api.get("/api/settings/export?format=env", headers=admin)

    assert ini.status_code == 200
    assert "gsk-abc" not in ini.text and "gsk-abc" not in env.text
    assert "[llm]" in ini.text and "api_key = < hidden >" in ini.text
    assert "attachment" in ini.headers["content-disposition"]


def test_setup_is_closed_once_users_exist(api):
    assert api.get("/api/auth/setup").json() == {"needs_setup": False}
    response = api.post(
        "/api/auth/setup",
        json={"email": "intruder@example.com", "password": "long-enough-pass"},
    )
    assert response.status_code == 400


def test_repeated_wrong_passwords_lock_the_account(api, analyst):
    wrong = {"email": "analyst@example.com", "password": "wrong-password"}
    for _ in range(10):
        assert api.post("/api/auth/login", json=wrong).status_code == 401
    right = {"email": "analyst@example.com", "password": ANALYST_PASSWORD}
    locked = api.post("/api/auth/login", json=right)
    assert locked.status_code == 401
    assert "Too many wrong passwords" in locked.json()["error"]["message"]
    # Sessions that already exist keep working.
    assert api.get("/api/auth/me", headers=analyst).status_code == 200


def test_a_successful_sign_in_resets_the_failure_count(api):
    wrong = {"email": "analyst@example.com", "password": "wrong-password"}
    right = {"email": "analyst@example.com", "password": ANALYST_PASSWORD}
    for _ in range(3):
        for _ in range(9):
            api.post("/api/auth/login", json=wrong)
        assert api.post("/api/auth/login", json=right).status_code == 200


def test_the_metastore_cannot_be_added_as_a_source(api, admin, metastore_url):
    response = api.post(
        "/api/sources", headers=admin, json={"name": "meta", "url": metastore_url}
    )
    assert response.status_code == 400
    assert "metastore" in response.json()["error"]["message"]
    assert api.get("/api/sources", headers=admin).json() == []


def test_oversized_requests_are_refused_before_they_are_read(api, admin):
    big_json = api.post(
        "/api/sources",
        headers={**admin, "Content-Type": "application/json"},
        content=b'{"name": "x", "url": "' + b"a" * (3 * 1024 * 1024) + b'"}',
    )
    assert big_json.status_code == 413
    assert big_json.json()["error"]["type"] == "TooLarge"
    # Uploads may be larger, up to the upload limit (1 MB here) per attached file.
    huge_upload = upload(
        api, admin, "huge", "huge.csv", b"a,b\n" + b"1,2\n" * (4 * 1024 * 1024)
    )
    assert huge_upload.status_code == 413


def test_a_model_usage_limit_gets_its_own_message(api, analyst, shop, replies):
    class RateLimited(Exception):
        status_code = 429

    def limited(messages):
        raise RateLimited("Rate limit reached for model in organization org_secret")

    replies.llm.invoke = limited
    response = api.post(
        f"/api/sources/{shop}/ask", headers=analyst, json={"question": "How many?"}
    )
    assert response.status_code == 503
    message = response.json()["error"]["message"]
    assert "usage limit" in message
    assert "org_secret" not in message


def test_every_question_is_traced_step_by_step(
    api, admin, analyst, shop, replies, traced
):
    replies(sql_reply("SELECT count(*) AS orders FROM public.orders"))
    answer = api.post(
        f"/api/sources/{shop}/ask", headers=analyst, json={"question": "How many?"}
    ).json()
    trace_id = answer["trace_id"]
    assert trace_id and len(trace_id) == 32

    history = api.get(f"/api/history/{answer['id']}", headers=analyst).json()
    assert history["trace_id"] == trace_id

    listed = api.get("/api/traces", headers=analyst).json()
    assert [t["trace_id"] for t in listed] == [trace_id]
    assert listed[0]["operation"] == "question"
    assert listed[0]["summary"] == "How many?"
    assert listed[0]["status"] == "ok"
    assert listed[0]["queries"] == 1

    detail = api.get(f"/api/traces/{trace_id}", headers=analyst).json()
    names = [s["name"] for s in detail["spans"]]
    assert names[0] == "question"
    assert {"agent generate", "agent validate", "agent execute"} <= set(names)
    query = next(s for s in detail["spans"] if s["name"] == "query postgresql")
    assert query["attributes"]["db.query.text"].startswith("SELECT count(*)")
    assert query["attributes"]["db.response.returned_rows"] == 1
    root = detail["spans"][0]
    assert root["attributes"]["datalyst.status"] == "success"
    assert root["attributes"]["datalyst.request_id"]

    # Traces are private to the person who asked; admins see everyone's.
    assert api.get("/api/traces", headers=admin).json() == []
    assert len(api.get("/api/traces?everyone=true", headers=admin).json()) == 1
    assert api.get(f"/api/traces/{trace_id}", headers=admin).status_code == 200
    assert api.get("/api/traces?everyone=true", headers=analyst).status_code == 403


def test_a_run_query_is_traced_and_others_cannot_read_it(
    api, admin, analyst, shop, traced
):
    api.post(
        f"/api/sources/{shop}/query",
        headers=admin,
        json={"sql": "SELECT count(*) FROM public.orders"},
    )
    [trace] = api.get("/api/traces?operation=query", headers=admin).json()
    assert trace["summary"] == "SELECT count(*) FROM public.orders"
    assert (
        api.get(f"/api/traces/{trace['trace_id']}", headers=analyst).status_code == 404
    )
    assert api.get("/api/traces/not-an-id", headers=admin).status_code == 422


def test_users_see_that_their_question_failed_but_not_the_internals(
    api, admin, analyst, shop, replies, traced
):
    response = api.post(
        f"/api/sources/{shop}/ask", headers=analyst, json={"question": "Anything"}
    )
    assert response.status_code == 502

    [trace] = api.get("/api/traces?status=error", headers=analyst).json()
    mine = api.get(f"/api/traces/{trace['trace_id']}", headers=analyst).json()
    assert "no more replies" not in str(mine)
    assert mine["spans"][0]["status"] == "error"

    theirs = api.get(f"/api/traces/{trace['trace_id']}", headers=admin).json()
    assert "no more replies" in str(theirs)

    history = api.get("/api/history", headers=analyst).json()
    assert history[0]["trace_id"] == trace["trace_id"]


def test_log_lines_are_kept_with_their_trace_and_shown_to_admins(
    api, admin, analyst, metastore, traced
):
    import logging

    from datalyst import telemetry
    from datalyst.telemetry.store import MetastoreLogHandler

    handler = MetastoreLogHandler(metastore.traces, "datalyst-api", flush_every=60)
    log = logging.getLogger("datalyst.test")
    log.addHandler(handler)
    log.setLevel(logging.INFO)
    try:
        with telemetry.operation("question", "question", user_id=None):
            trace_id = telemetry.current_trace_id()
            log.info("looking up tables")
            try:
                raise ValueError("secret detail")
            except ValueError:
                log.exception("step failed")
        log.warning("disk almost full")
        handler.flush()
    finally:
        log.removeHandler(handler)
        handler.close()

    detail = api.get(f"/api/traces/{trace_id}", headers=admin).json()
    assert [entry["message"].splitlines()[0] for entry in detail["logs"]] == [
        "looking up tables",
        "step failed",
    ]
    assert "secret detail" in detail["logs"][1]["message"]

    warnings = api.get("/api/logs?level=WARNING", headers=admin).json()
    assert next(entry["message"] for entry in warnings) == "disk almost full"
    assert api.get("/api/logs", headers=analyst).status_code == 403

    traced.purge(__import__("datetime").timedelta(0))
    assert api.get("/api/traces?everyone=true", headers=admin).json() == []
    assert api.get("/api/logs", headers=admin).json() == []


def test_everyone_learns_the_upload_limit(api, analyst):
    me = api.get("/api/auth/me", headers=analyst).json()
    assert me["limits"] == {"max_upload_mb": 1}


def test_everyone_learns_what_is_switched_off(api, admin, analyst):
    def features(headers):
        me = api.get("/api/auth/me", headers=headers).json()
        return me["uploads"], me["memory"]

    everything = {"enabled": True, "learn": True}
    assert features(analyst) == (True, everything)
    values = {"files.user_uploads": False, "memory.learn": False}
    api.put("/api/settings", headers=admin, json={"values": values})
    assert features(analyst) == (False, {"enabled": True, "learn": False})
    assert features(admin) == (True, {"enabled": True, "learn": False})


def test_a_question_can_be_spoken(api, admin, analyst, shop):
    from tests.speech_server import SpeechServer, recording

    server = SpeechServer()
    try:
        assert api.get("/api/auth/me", headers=analyst).json()["voice"] is False
        settings = {
            "voice.provider": "local",
            "voice.model": "whisper",
            "voice.base_url": server.url,
        }
        saved = api.put("/api/settings", headers=admin, json={"values": settings})
        assert saved.status_code == 200, saved.text
        assert api.get("/api/auth/me", headers=analyst).json()["voice"] is True

        def send(headers, source_id=shop, audio=None):
            return api.post(
                f"/api/sources/{source_id}/transcribe",
                headers=headers,
                files={"audio": ("q.wav", audio or recording(), "audio/wav")},
            )

        assert send(analyst).json() == {"text": "How many orders are paid?"}
        assert send({}).status_code == 401
        assert send(analyst, source_id=99999).status_code in (403, 404)
        tested = api.post(
            "/api/settings/test", headers=admin, json={"target": "voice"}
        ).json()
        assert tested["ok"] is True and "whisper" in tested["detail"]
        server.requests.clear()
        silent = send(analyst, audio=recording(loudness=0))
        assert silent.status_code == 400 and "hear" in silent.text
        assert server.requests == []
        server.status = 401
        failed = send(analyst)
        assert failed.status_code == 502 and "sk-secret" not in failed.text
    finally:
        server.close()


FORMULA = "Net revenue = (total_cents - 0.10*total_cents)/100.0 for paid orders only."
COUNT = sql_reply("SELECT count(*) AS n FROM public.orders")


def _ask(api, headers, source, question, chat=None):
    response = api.post(
        f"/api/sources/{source}/ask",
        headers=headers,
        json={"question": question, "conversation_id": chat},
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_guidance_given_with_a_question_lasts_the_whole_chat(
    api, analyst, shop, replies
):
    replies(*[COUNT] * 11)
    chat = _ask(api, analyst, shop, f"{FORMULA} What was it in May?")["conversation_id"]
    for i in range(10):
        _ask(api, analyst, shop, f"Orders number {i}?", chat)

    prompt = replies.llm.prompts[-1]
    assert FORMULA in prompt and "Orders number 8?" in prompt
    assert "Orders number 1?" not in prompt


def test_guidance_survives_a_question_that_failed(api, analyst, shop, replies):
    wrong = sql_reply("SELECT nope FROM public.orders")
    replies(wrong, wrong, wrong, COUNT)
    first = _ask(api, analyst, shop, f"{FORMULA} What was it in May?")
    assert first["error"]

    _ask(api, analyst, shop, "And in June?", first["conversation_id"])

    assert FORMULA in replies.llm.prompts[-1]


def test_a_remembered_formula_is_exact_here_and_in_later_chats(
    api, analyst, shop, replies
):
    replies("REMEMBER (all): Net revenue is minus 10%\nNO_QUESTION", COUNT, COUNT)
    told = _ask(api, analyst, shop, f"Remember that {FORMULA}")
    assert told["memory_notes"] == [f"Remembered: {FORMULA}"] and not told["noted"]

    _ask(api, analyst, shop, "Net revenue?", told["conversation_id"])
    assert f"Instruction: Remember that {FORMULA}" in replies.llm.prompts[-1]
    _ask(api, analyst, shop, "Net revenue?")
    assert f"- {FORMULA}" in replies.llm.prompts[-1]


def test_what_cannot_be_saved_still_holds_for_the_chat(api, analyst, shop, replies):
    long = "margin is " + " + ".join(f"col_{i} * 0.{i}" for i in range(90))
    replies(f"REMEMBER (all): {long}\nNO_QUESTION", COUNT)

    told = _ask(api, analyst, shop, f"Remember that {long}")
    assert told["noted"] and "longer than 1000" in told["memory_notes"][0]
    assert api.get("/api/memories", headers=analyst).json() == []

    _ask(api, analyst, shop, "Margin?", told["conversation_id"])
    assert long in replies.llm.prompts[-1]


def test_instructions_hold_when_a_chat_remembers_no_questions(
    api, admin, analyst, shop, replies
):
    api.put("/api/settings", headers=admin, json={"values": {"memory.turns": 0}})
    replies("NOTED", COUNT, COUNT)
    chat = _ask(api, analyst, shop, "Take the country from customers")[
        "conversation_id"
    ]
    _ask(api, analyst, shop, "How many orders?", chat)
    _ask(api, analyst, shop, "How many of those?", chat)

    prompt = replies.llm.prompts[-1]
    assert "Instruction: Take the country from customers" in prompt
    assert "How many orders?" not in prompt


def test_questions_that_sound_like_guidance_do_not_push_out_instructions(
    api, analyst, shop, replies
):
    replies("NOTED", *[COUNT] * 26)
    chat = _ask(api, analyst, shop, "Take the country from customers")[
        "conversation_id"
    ]
    for i in range(26):
        _ask(api, analyst, shop, f"Orders without number {i}?", chat)

    assert "Instruction: Take the country from customers" in replies.llm.prompts[-1]


def test_a_mistyped_email_is_explained_plainly(api, admin):
    response = api.post(
        "/api/users",
        headers=admin,
        json={"email": "uma.example.com", "password": "long-enough-pass"},
    )
    assert response.status_code == 422
    assert response.json()["error"]["message"] == (
        "Enter a valid email address, such as ana@example.com."
    )


def test_a_source_can_be_named_freely_but_not_as_someones_chat_files(
    api, admin, analyst, other
):
    created = upload(api, analyst, "Uma's File")
    assert created.status_code == 201, created.text
    assert created.json()["name"] == "umas-file"

    for number in range(1, 5):
        taken = upload(api, analyst, f"Uploads {number}")
        assert taken.status_code == 400
        assert "attached in chats" in taken.json()["error"]["message"]
    assert attach(api, other, ("a.csv", b"a\n1\n")).status_code == 201


def test_uploads_at_the_same_moment_respect_the_limit(api, analyst):
    with ThreadPoolExecutor(6) as pool:
        codes = list(
            pool.map(lambda n: upload(api, analyst, f"s{n}").status_code, range(6))
        )
    assert sorted(codes) == [201, 201, 400, 400, 400, 400]


def test_first_files_attached_at_the_same_moment_are_all_kept(api, analyst):
    def one(number):
        return attach(api, analyst, (f"t{number}.csv", b"a\n1\n"))

    with ThreadPoolExecutor(5) as pool:
        answers = list(pool.map(one, range(5)))
    assert [a.status_code for a in answers] == [201] * 5
    source = answers[0].json()["source"]["id"]
    files = api.get(f"/api/sources/{source}/files", headers=analyst).json()
    assert {f["table"] for f in files} == {f"t{n}" for n in range(5)}


def test_passwords_are_not_remembered_from_the_memory_page(api, analyst):
    refused = api.post(
        "/api/memories", headers=analyst, json={"text": "my password is hunter2hunter2"}
    )
    assert refused.status_code == 400
    assert "password or key" in refused.json()["error"]["message"]
    fine = api.post(
        "/api/memories", headers=analyst, json={"text": "Revenue means paid orders"}
    )
    assert fine.status_code == 201
    changed = api.put(
        f"/api/memories/{fine.json()['id']}",
        headers=analyst,
        json={"text": "api_key = abcdefgh12345678"},
    )
    assert changed.status_code == 400
    kept = api.get("/api/memories", headers=analyst).json()
    assert [m["text"] for m in kept] == ["Revenue means paid orders"]


def test_guessing_the_current_password_locks_the_account(api, analyst):
    def change(current):
        return api.post(
            "/api/auth/password",
            headers=analyst,
            json={"current_password": current, "new_password": "another-long-one"},
        )

    for _ in range(10):
        assert "current password is wrong" in change("wrong").text
    locked = change(ANALYST_PASSWORD)
    assert locked.status_code == 401 and "Too many wrong passwords" in locked.text


def test_a_blocked_admin_can_be_removed(api, admin):
    user = api.post(
        "/api/users",
        headers=admin,
        json={"email": "old@example.com", "password": "long-enough-1", "role": "admin"},
    ).json()["id"]
    blocked = api.patch(f"/api/users/{user}", headers=admin, json={"active": False})
    assert blocked.status_code == 200
    assert api.delete(f"/api/users/{user}", headers=admin).status_code == 204


def test_hidden_characters_and_odd_numbers_never_break_the_server(
    api, admin, analyst, shop, replies
):
    replies("QUESTION: how many\nTERMS: orders", sql_reply(COUNT_ORDERS))
    asked = api.post(
        f"/api/sources/{shop}/ask", headers=analyst, json={"question": "how\x00 many"}
    )
    assert asked.status_code == 200 and asked.json()["question"] == "how many"
    saved = api.post("/api/memories", headers=analyst, json={"text": "a\x00 rule"})
    assert saved.json()["text"] == "a rule"
    for text in ("  ", "\x00"):
        for path in ("/api/memories", f"/api/sources/{shop}/ask"):
            blank = {"text": text, "question": text}
            assert api.post(path, headers=analyst, json=blank).status_code == 422
    note = {"value": 1, "note": "\x00ok"}
    path = f"/api/history/{asked.json()['id']}/feedback"
    assert api.post(path, headers=analyst, json=note).status_code == 204
    named = {"values": {"llm.model": "a\x00b"}, "reset": []}
    assert api.put("/api/settings", headers=admin, json=named).status_code == 200
    assert api.get("/api/traces?search=%00", headers=admin).status_code == 200

    huge = "9" * 20
    for path in (
        "/api/history?limit=-1",
        "/api/history?offset=-5",
        f"/api/history?offset={huge}",
        f"/api/history?source_id={huge}",
        "/api/conversations?limit=-1",
        "/api/usage?days=99999999999",
    ):
        assert api.get(path, headers=admin).status_code in (200, 422), path


def test_an_unexpected_error_is_answered_and_the_next_request_works(
    api, admin, monkeypatch
):
    def broken(*args, **kwargs):
        raise RuntimeError("secret detail")

    monkeypatch.setattr(api.app.state.services.metastore.users, "all", broken)
    failed = api.get("/api/users", headers=admin)
    assert failed.status_code == 500 and "secret detail" not in failed.text
    assert api.get("/api/auth/me", headers=admin).status_code == 200


def test_an_email_nobody_has_is_locked_like_an_account(api):
    wrong = {"email": "nobody-here@example.com", "password": "wrong-password"}
    told = [
        api.post("/api/auth/login", json=wrong).json()["error"]["message"]
        for _ in range(11)
    ]
    assert set(told[:10]) == {"Wrong email or password."}
    assert "Too many wrong passwords" in told[10]


def test_settings_refuse_a_body_they_do_not_know(api, admin):
    sent = api.put("/api/settings", headers=admin, json={"llm.model": "x"})
    assert sent.status_code == 422


def test_a_schema_without_tables_is_refused(api, admin, database_url):
    body = {"name": "typo", "url": database_url, "include_schemas": ["pubic"]}
    refused = api.post("/api/sources", headers=admin, json=body)
    assert refused.status_code == 400
    assert "No tables found in the schema 'pubic'" in refused.text


def test_a_connection_that_is_gone_is_told_plainly(database_url):
    gone = with_database(database_url, "no_such_database", READ_ONLY_ROLE)
    source = PostgresDataSource(gone, connect_timeout_seconds=1)
    try:
        with pytest.raises(DatabaseUnreachableError, match="can't be reached"):
            source.execute("SELECT 1")
    finally:
        source.close()


@pytest.fixture
def people(api, admin, metastore):
    """A second source, about something else than the shop."""
    source = _upload(api, admin, "people", "employees.csv", b"name,salary\nAna,10\n")
    api.put(
        f"/api/sources/{source}/access",
        headers=admin,
        json={"open_to_all": True, "user_ids": []},
    )
    # Reads the structure, as a worker would.
    tables = api.get(f"/api/sources/{source}/tables", headers=admin)
    assert tables.status_code == 200, tables.text
    return source


def _upload(api, headers, name, filename, content):
    response = api.post(
        "/api/sources/upload",
        headers=headers,
        data={"name": name, "llm_data_policy": "names"},
        files={"file": (filename, content)},
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _anywhere(api, headers, question, status=200, **more):
    response = api.post(
        "/api/ask", headers=headers, json={"question": question, **more}
    )
    assert response.status_code == status, response.text
    return response.json()


def test_a_question_finds_its_source(api, admin, analyst, shop, people, replies):
    api.get(f"/api/sources/{shop}/tables", headers=admin)  # reads the structure
    salaries = sql_reply("SELECT sum(salary) AS n FROM main.employees")
    replies("SOURCE: 1\nOTHERS: NONE\nSURE: YES", salaries, salaries)

    found = _anywhere(api, analyst, "Sum of the salary of employees?")

    assert found["type"] == "answer"
    assert found["source"] == {"id": people, "name": "people", "kind": "files"}
    assert found["answer"]["result"]["rows"] == [[10]]
    offered = replies.llm.prompts[0]
    assert "- employees" in offered and "- orders" in offered
    assert "Ana" not in offered

    # The chat stays there, without asking the model for a source again.
    chat = found["answer"]["conversation_id"]
    again = _anywhere(api, analyst, "again?", conversation_id=chat)
    assert again["source"]["id"] == people and len(replies.llm.prompts) == 3
    assert again["answer"]["conversation_id"] == chat
    _anywhere(api, admin, "again?", status=404, conversation_id=chat)
    _anywhere(api, analyst, "again?", status=404, conversation_id=chat, source_id=shop)


def test_an_unclear_question_runs_and_saves_nothing(
    api, admin, analyst, shop, people, replies
):
    replies("SOURCE: 1\nOTHERS: 2\nSURE: NO", sql_reply(COUNT_ORDERS))

    offered = _anywhere(api, analyst, "How many are there?")

    assert offered["type"] == "suggestion" and "answer" not in offered
    choices = [offered["source"], *offered["alternatives"]]
    assert {c["id"] for c in choices} == {shop, people}
    assert api.get("/api/history", headers=analyst).json() == []
    assert api.get("/api/conversations", headers=analyst).json() == []

    chosen = _anywhere(api, analyst, "How many are there?", source_id=shop)
    assert chosen["type"] == "answer" and chosen["source"]["id"] == shop


def test_routing_only_sees_what_the_person_may_use(
    api, admin, analyst, shop, people, replies
):
    _anywhere(api, {}, "How many orders?", status=401)
    only = {"open_to_all": False, "user_ids": []}
    api.put(f"/api/sources/{people}/access", headers=admin, json=only)
    replies(sql_reply(COUNT_ORDERS))
    answered = _anywhere(api, analyst, "Sum of the salary of employees?")
    assert answered["source"]["id"] == shop
    assert "people" not in "".join(replies.llm.prompts)  # one source: nothing to choose
    refused = _anywhere(api, analyst, "Salaries?", status=403, source_id=people)
    assert "people" not in str(refused)

    api.put(f"/api/sources/{shop}/access", headers=admin, json=only)
    refused = _anywhere(api, analyst, "How many orders?", status=403)
    assert "Ask an admin" in refused["error"]["message"]
    assert api.get("/api/examples", headers=analyst).json() == []


def test_a_failing_model_leaves_the_choice_to_the_search(
    api, admin, analyst, shop, people
):
    """No replies: every call of the model fails."""
    api.get(f"/api/sources/{shop}/tables", headers=admin)
    assert _anywhere(api, analyst, "Tell me a joke")["source"] is None
    failed = _anywhere(api, analyst, "salary of employees", status=502)
    assert failed["error"]["conversation_id"]
    [entry] = api.get("/api/history", headers=analyst).json()
    assert entry["source_id"] == people


def test_examples_of_every_source_are_suggested(
    api, admin, analyst, shop, people, replies
):
    api.put(
        f"/api/sources/{shop}/glossary/turnover",
        headers=admin,
        json={"definition": "Total of paid orders."},
    )
    for source, question, sql in (
        (shop, "How many orders?", COUNT_ORDERS),
        (people, "Who works here?", "SELECT name FROM main.employees"),
    ):
        saved = api.post(
            f"/api/sources/{source}/examples",
            headers=admin,
            json={"question": question, "sql": sql},
        )
        assert saved.status_code == 201, saved.text
    shown = api.get("/api/examples", headers=analyst).json()
    assert {(e["question"], e["source"]["id"]) for e in shown} == {
        ("How many orders?", shop),
        ("Who works here?", people),
    }
    assert len(api.get("/api/examples?limit=1", headers=analyst).json()) == 1
    # Business terms and examples help to find the source, too.
    replies("no idea")
    offered = _anywhere(api, analyst, "turnover")
    assert offered["type"] == "suggestion" and offered["source"]["id"] == shop


def test_a_question_can_be_spoken_before_a_source_is_chosen(
    api, admin, analyst, shop, people
):
    from tests.speech_server import SpeechServer, recording

    server = SpeechServer()
    try:
        settings = {
            "voice.provider": "local",
            "voice.model": "whisper",
            "voice.base_url": server.url,
        }
        api.put("/api/settings", headers=admin, json={"values": settings})
        sent = {"files": {"audio": ("q.wav", recording(), "audio/wav")}}
        heard = api.post("/api/transcribe", headers=analyst, **sent)
        assert heard.json() == {"text": "How many orders are paid?"}
        assert api.post("/api/transcribe", **sent).status_code == 401
    finally:
        server.close()


def test_many_memories_at_once_stay_within_the_limit(api, analyst):
    def save(i):
        return api.post(
            "/api/memories", headers=analyst, json={"text": f"fact {i}"}
        ).status_code

    with ThreadPoolExecutor(12) as pool:
        codes = list(pool.map(save, range(24)))
    assert sorted(set(codes)) == [201, 400] and codes.count(201) == 3
    assert len(api.get("/api/memories", headers=analyst).json()) == 3
    # The same thing again is not a new one: it fits when memory is full.
    text = api.get("/api/memories", headers=analyst).json()[-1]["text"]
    again = api.post("/api/memories", headers=analyst, json={"text": text.upper()})
    assert again.status_code == 201
    assert len(api.get("/api/memories", headers=analyst).json()) == 3


def test_a_source_can_be_named_in_any_script(api, admin, database_url):
    made = api.post(
        "/api/sources",
        headers=admin,
        json={"name": "बिक्री डेटा 2026", "url": database_url},
    )
    assert made.status_code == 201, made.text
    assert made.json()["name"] == "बिक्री-डेटा-2026"
    names = [s["name"] for s in api.get("/api/sources", headers=admin).json()]
    assert "बिक्री-डेटा-2026" in names


def test_two_attached_files_of_one_name_are_both_kept(api, analyst):
    sent = attach(api, analyst, ("orders.csv", ORDERS_CSV), ("orders.csv", b"x\n1\n"))
    assert sent.status_code == 201, sent.text
    tables = sent.json()["tables"]
    assert [t["table"] for t in tables] == ["orders", "orders_2"]
    assert "Several files" in tables[1]["notes"][0]


def test_questions_are_in_the_usage(api, admin, analyst, shop, replies):
    reply = replies.llm.invoke

    def as_the_real_models_are(messages):
        model = GenericFakeChatModel(
            messages=iter([reply(messages)]), callbacks=[UsageCounter("p:m")]
        )
        return model.invoke(messages)

    replies.llm.invoke = as_the_real_models_are
    replies("NONE", "```sql\nSELECT 1 AS one\n```", "```sql\nSELECT 1 AS one\n```")
    ask(api, analyst, shop, "What is one?")
    calls = len(replies.llm.prompts)
    assert calls > 0
    used = api.get("/api/usage", headers=admin, params={"source_id": shop}).json()
    assert used == [
        {
            "purpose": "question",
            "model": "p:m",
            "calls": calls,
            "input_tokens": 10 * calls,
            "output_tokens": 5 * calls,
        }
    ]
    assert api.get("/api/usage", headers=analyst).status_code == 403


def test_a_table_outside_the_chosen_schemas_is_never_read(
    api, admin, database_url, shop_admin, replies
):
    shop_admin.execute(
        f"""
        CREATE SCHEMA sales;
        CREATE TABLE sales.staff (name text);
        INSERT INTO sales.staff VALUES ('chosen');
        CREATE TABLE public.staff (name text);
        INSERT INTO public.staff VALUES ('not chosen');
        GRANT USAGE ON SCHEMA sales TO {READ_ONLY_ROLE};
        GRANT SELECT ON sales.staff, public.staff TO {READ_ONLY_ROLE};
        """
    )
    try:
        body = {"name": "sales", "url": database_url, "include_schemas": ["sales"]}
        source = api.post("/api/sources", headers=admin, json=body).json()["id"]
        url = f"/api/sources/{source}"
        found = api.post(
            f"{url}/query", headers=admin, json={"sql": "SELECT * FROM staff"}
        )
        assert found.json()["rows"] == [["chosen"]]

        replies(sql_reply("SELECT * FROM staff"))
        answer = api.post(
            f"{url}/ask", headers=admin, json={"question": "Who works here?"}
        ).json()
        assert answer["result"]["rows"] == [["chosen"]]
    finally:
        shop_admin.execute("DROP SCHEMA sales CASCADE; DROP TABLE public.staff")


def test_misspelt_fields_change_nothing(api, admin, shop):
    api.get(f"/api/sources/{shop}/tables", headers=admin)  # reads the structure
    table = f"/api/sources/{shop}/tables/public.orders"
    kept = {"description": "What people bought."}
    saved = api.put(f"{table}/description", headers=admin, json=kept)
    assert saved.status_code == 204, saved.text
    for method, path, wrong in (
        ("PUT", f"{table}/description", {"text": "Better."}),
        ("PUT", f"{table}/description", {}),
        ("PATCH", "/api/users/1", {"mail": "new@x.io"}),
        ("PATCH", "/api/users/1", {"password": ""}),
        ("POST", "/api/groups", {"name": "A", "users": [1]}),
        ("PUT", f"/api/sources/{shop}/glossary/x", {"definition": "a", "sql": "b"}),
    ):
        refused = api.request(method, path, headers=admin, json=wrong)
        assert refused.status_code in (400, 422), (path, wrong, refused.text)
    assert api.get(table, headers=admin).json()["description"] == kept["description"]


def test_every_error_has_the_same_shape_and_plain_words(api, admin, shop):
    def error(method, path, status, **sent):
        headers = {**admin, "Content-Type": "application/json"}
        answer = api.request(method, path, headers=headers, **sent)
        assert answer.status_code == status, answer.text
        assert answer.headers["x-request-id"]
        told = answer.json()["error"]
        assert set(told) == {"type", "message", "reference"} and told["reference"]
        return told["message"]

    assert "nothing at this address" in error("GET", "/api/nothing", 404)
    assert "kind of request" in error("DELETE", "/api/auth/me", 405)
    ask = f"/api/sources/{shop}/ask"
    assert "valid JSON" in error("POST", ask, 422, content=b"{")
    long = {"question": "x" * 2001}
    assert "at most 2,000 characters" in error("POST", ask, 422, json=long)
    assert "larger than" in error("POST", ask, 413, content=b"x" * 40_000_000)


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/api/auth/login", b'{"email": "a@b.io", "password": "\\ud83d"}'),
        ("/api/auth/login", b'{"email": "\\ud83d", "password": "x"}'),
        ("/api/users", b'{"email": "a@b.io", "password": "long-enough-\\ud83d"}'),
    ],
)
def test_half_an_emoji_is_refused(api, admin, path, body):
    headers = {**admin, "Content-Type": "application/json"}
    answer = api.post(path, headers=headers, content=body)
    assert answer.status_code == 422
    assert "broken" in answer.text or "valid email" in answer.text


def test_a_stored_password_stays_with_its_server(api, admin, database_url):
    body = {"name": "shop", "url": database_url}
    source = api.post("/api/sources", headers=admin, json=body).json()["id"]
    parts = urlsplit(database_url)
    at = f"{parts.scheme}://{parts.username}@"
    test = {"source_id": source, "connection": {"url": f"{at}127.0.0.1:1/x"}}
    refused = api.post("/api/sources/test-connection", headers=admin, json=test)
    assert refused.status_code == 400
    assert "Enter the password again" in refused.json()["error"]["message"]
    same = f"{at}{parts.hostname}:{parts.port}{parts.path}"
    test["connection"]["url"] = same
    tried = api.post("/api/sources/test-connection", headers=admin, json=test)
    assert tried.status_code == 200, tried.text
    # A slash in the password.
    wrong = {"url": "mysql://usr:pa/ss@127.0.0.1:3307/x"}
    refused = api.patch(f"/api/sources/{source}", headers=admin, json=wrong)
    assert refused.status_code == 400
    assert "%2F" in refused.json()["error"]["message"]


def test_columns_with_capitals_can_be_asked_for(api, admin, database_url, shop_admin):
    shop_admin.execute(
        f"""
        CREATE TABLE shifts (id int, "createdAt" date);
        INSERT INTO shifts VALUES (1, '2026-01-05');
        GRANT SELECT ON shifts TO {READ_ONLY_ROLE};
        """
    )
    try:
        body = {"name": "shifts", "url": database_url}
        source = api.post("/api/sources", headers=admin, json=body).json()["id"]
        url = f"/api/sources/{source}/query"
        query = 'SELECT s."createdAt" FROM public.shifts AS s ORDER BY "createdAt"'
        found = api.post(url, headers=admin, json={"sql": query})
        assert found.json()["rows"] == [["2026-01-05"]], found.text
        # PostgreSQL wouldn't find it without the quotes.
        query = "SELECT createdAt FROM public.shifts"
        refused = api.post(url, headers=admin, json={"sql": query})
        assert 'shifts."createdAt"' in refused.json()["error"]["message"]
    finally:
        shop_admin.execute("DROP TABLE shifts")


def test_a_name_and_an_email_can_be_corrected(api, admin, analyst):
    address = f"/api/users/{user_id(api, admin)}"
    new = {"email": "renamed@example.com", "name": " Renamed "}
    changed = api.patch(address, headers=admin, json=new).json()
    assert (changed["email"], changed["name"]) == ("renamed@example.com", "Renamed")
    # The person stays signed in, and signs in with the new address from now on.
    assert api.get("/api/auth/me", headers=analyst).status_code == 200
    login = {"email": "renamed@example.com", "password": ANALYST_PASSWORD}
    assert api.post("/api/auth/login", json=login).status_code == 200
    mine = api.get("/api/auth/me", headers=admin).json()["user"]["email"]
    taken = api.patch(address, headers=admin, json={"email": mine.upper()})
    assert taken.status_code == 400 and "exists" in taken.text
    odd = api.patch(address, headers=admin, json={"email": "no address"})
    assert odd.status_code == 422
    assert api.patch(address, headers=analyst, json=new).status_code == 403
