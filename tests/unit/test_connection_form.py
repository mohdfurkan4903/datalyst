"""What the connection form sends to the API, driven with Streamlit's AppTest."""

from streamlit.testing.v1 import AppTest


def _form(current=None):
    def app(current):
        import streamlit as st

        from ui.views.connection_form import connection_form

        connection, problems = connection_form("k", current)
        st.session_state["connection"] = connection
        st.session_state["problems"] = problems

    test = AppTest.from_function(app, args=(current,))
    test.run()
    return test


def _result(test: AppTest) -> tuple[dict, list[str]]:
    assert not test.exception, test.exception
    return test.session_state["connection"], test.session_state["problems"]


def test_new_connection_from_fields():
    test = _form()
    test.text_input(key="k-host").input("db.internal").run()
    test.text_input(key="k-db").input("sales").run()
    test.text_input(key="k-user").input("ro@corp").run()
    test.text_input(key="k-password").input("p:ss").run()
    connection, problems = _result(test)
    assert problems == []
    assert connection == {
        "url": "postgresql://ro%40corp@db.internal:5432/sales",
        "password": "p:ss",
    }


def test_missing_fields_are_listed():
    _, problems = _result(_form())
    assert problems == ["Enter the host.", "Enter the user."]


def test_mysql_gets_its_own_default_port():
    test = _form()
    test.selectbox(key="k-kind").select("mysql").run()
    test.text_input(key="k-host").input("h").run()
    test.text_input(key="k-user").input("u").run()
    connection, _ = _result(test)
    assert connection["url"] == "mysql://u@h:3306/"


def test_cloud_sign_in_sends_no_password():
    test = _form()
    test.text_input(key="k-host").input("db.abc.eu-west-1.rds.amazonaws.com").run()
    test.text_input(key="k-user").input("datalyst").run()
    test.selectbox(key="k-signin-other").select("aws").run()
    connection, problems = _result(test)
    assert problems == []
    assert connection["cloud_auth"] == {"provider": "aws"}
    assert connection["password"] == ""


def test_tls_and_ssh_sections():
    test = _form()
    test.text_input(key="k-host").input("h").run()
    test.text_input(key="k-user").input("u").run()
    test.selectbox(key="k-tlsmode").select("verify-full").run()
    test.checkbox(key="k-ssh").check().run()
    test.text_input(key="k-sshhost").input("bastion").run()
    test.text_input(key="k-sshuser").input("tunnel").run()
    _, problems = _result(test)
    assert problems == ["Upload the SSH private key."]

    test.radio(key="k-sshauth").set_value("password").run()
    test.text_input(key="k-sshpw").input("secret").run()
    connection, problems = _result(test)
    assert problems == []
    assert connection["tls"] == {"mode": "verify-full"}
    assert connection["ssh"] == {
        "host": "bastion",
        "port": 22,
        "user": "tunnel",
        "password": "secret",
        "private_key": "",
        "passphrase": "",
    }


CURRENT = {
    "kind": "postgresql",
    "host": "db.internal",
    "port": 5433,
    "database": "sales",
    "user": "analyst",
    "has_password": True,
    "query": "application_name=x",
    "tls": {
        "mode": "verify-ca",
        "has_ca_cert": True,
        "has_client_cert": False,
        "has_client_key": False,
    },
    "ssh": {
        "host": "bastion",
        "port": 2222,
        "user": "tunnel",
        "host_key": "ssh-ed25519 AAAA",
        "has_password": False,
        "has_private_key": True,
        "has_passphrase": True,
        "host_key_fingerprint": "SHA256:abc",
    },
    "cloud_auth": None,
}


def test_editing_leaves_saved_secrets_out():
    connection, problems = _result(_form(CURRENT))
    assert problems == []
    # Nothing secret is sent, so the server keeps what it has.
    assert connection == {
        "url": "postgresql://analyst@db.internal:5433/sales?application_name=x",
        "tls": {"mode": "verify-ca"},
        "ssh": {"host": "bastion", "port": 2222, "user": "tunnel", "password": ""},
    }


def test_editing_can_remove_saved_secrets():
    test = _form(CURRENT)
    test.checkbox(key="k-nopw").check().run()
    test.checkbox(key="k-rm-ca_cert").check().run()
    test.checkbox(key="k-forget").check().run()
    connection, _ = _result(test)
    assert connection["password"] == ""
    assert connection["tls"]["ca_cert"] == ""
    assert connection["ssh"]["host_key"] == ""


def test_turning_tls_off_drops_saved_certificates():
    test = _form(CURRENT)
    test.selectbox(key="k-tlsmode").select("disable").run()
    connection, _ = _result(test)
    assert connection["tls"] == {"mode": "disable", "ca_cert": ""}


def test_editing_by_url_keeps_the_saved_address_when_left_empty():
    test = _form(CURRENT)
    test.radio(key="k-how").set_value("url").run()
    connection, problems = _result(test)
    assert problems == []
    assert "url" not in connection


def test_sql_server_fields():
    test = _form()
    test.selectbox(key="k-kind").select("sqlserver").run()
    test.text_input(key="k-host").input("sql.corp").run()
    test.text_input(key="k-db").input("Sales").run()
    test.text_input(key="k-user").input("analyst").run()
    test.text_input(key="k-password").input("pw").run()
    connection, problems = _result(test)
    assert problems == []
    assert connection == {
        "url": "sqlserver://analyst@sql.corp:1433/Sales",
        "password": "pw",
    }
    # Only the sign-ins SQL Server has, and no client certificates.
    assert test.selectbox(key="k-signin-sqlserver").options == [
        "SQL Server login and password",
        "Microsoft Entra ID (Azure SQL)",
    ]
    assert not [u for u in test.get("file_uploader") if "Client" in u.label]


def test_sql_server_named_instance_leaves_the_port_out():
    test = _form()
    test.selectbox(key="k-kind").select("sqlserver").run()
    test.text_input(key="k-host").input("sql.corp").run()
    test.text_input(key="k-user").input("u").run()
    test.text_input(key="k-query").input("instance=SQLEXPRESS").run()
    connection, _ = _result(test)
    assert connection["url"] == "sqlserver://u@sql.corp/?instance=SQLEXPRESS"


def test_sql_server_entra_id_sign_in():
    test = _form()
    test.selectbox(key="k-kind").select("sqlserver").run()
    test.text_input(key="k-host").input("srv.database.windows.net").run()
    test.text_input(key="k-user").input("ignored").run()
    test.selectbox(key="k-signin-sqlserver").select("azure").run()
    connection, _ = _result(test)
    assert connection["cloud_auth"] == {"provider": "azure"}
    assert connection["password"] == ""


def test_editing_a_sql_server_source_drops_saved_client_certificates():
    current = {
        "kind": "sqlserver",
        "host": "h",
        "port": 1433,
        "database": "d",
        "user": "u",
        "has_password": True,
        "tls": {
            "mode": "require",
            "has_ca_cert": False,
            "has_client_cert": True,
            "has_client_key": True,
        },
        "ssh": None,
        "cloud_auth": None,
    }
    connection, _ = _result(_form(current))
    assert connection["tls"] == {"mode": "require", "client_cert": "", "client_key": ""}


def test_a_sqlite_file_needs_only_its_path():
    test = _form()
    test.selectbox(key="k-kind").select("sqlite").run()
    assert _result(test)[1] == ["Enter the file's path."]
    test.text_input(key="k-file").input("/sales/my shop.db").run()
    connection, problems = _result(test)
    assert problems == []
    assert connection == {"url": "sqlite:///sales/my%20shop.db"}


def test_editing_a_sqlite_source_shows_its_path():
    test = _form({"kind": "sqlite", "database": "sales/my shop.db"})
    assert test.text_input(key="k-file").value == "sales/my shop.db"
    assert _result(test)[0] == {"url": "sqlite:///sales/my%20shop.db"}


def test_a_sqlite_address_has_no_sign_in_or_tls():
    test = _form()
    test.radio(key="k-how").set_value("url").run()
    test.text_input(key="k-url").input("sqlite:///shop.db").run()
    assert _result(test) == ({"url": "sqlite:///shop.db"}, [])


def test_oracle_asks_for_a_service_and_a_password():
    test = _form()
    test.selectbox(key="k-kind").select("oracle").run()
    test.text_input(key="k-host").input("ora.corp").run()
    test.text_input(key="k-user").input("analyst").run()
    assert _result(test)[1] == ["Enter the service name."]
    assert test.selectbox(key="k-signin-oracle").options == ["User name and password"]
    assert not any("Prefer" in o for o in test.selectbox(key="k-tlsmode").options)

    test.text_input(key="k-db").input("SALES").run()
    test.text_input(key="k-password").input("pw").run()
    connection, problems = _result(test)
    assert problems == []
    assert connection == {
        "url": "oracle://analyst@ora.corp:1521/SALES",
        "password": "pw",
    }


def test_clickhouse_uses_its_http_port_and_explains_encryption():
    test = _form()
    test.selectbox(key="k-kind").select("clickhouse").run()
    test.text_input(key="k-host").input("ch.corp").run()
    test.text_input(key="k-user").input("analyst").run()
    assert test.selectbox(key="k-signin-clickhouse").options == [
        "User name and password"
    ]
    modes = test.selectbox(key="k-tlsmode").options
    assert "8443" in modes[0] and not any("Prefer" in mode for mode in modes)

    test.text_input(key="k-password").input("pw").run()
    connection, problems = _result(test)
    assert problems == []
    assert connection == {
        "url": "clickhouse://analyst@ch.corp:8123/",
        "password": "pw",
    }


def test_mongodb_takes_several_hosts_srv_addresses_and_no_user():
    test = _form()
    test.selectbox(key="k-kind").select("mongodb").run()
    test.text_input(key="k-host").input("db.corp").run()
    assert _result(test)[1] == ["Enter the database name."]
    test.text_input(key="k-db").input("sales").run()
    assert _result(test) == ({"url": "mongodb://db.corp:27017/sales"}, [])
    assert not any("Prefer" in m for m in test.selectbox(key="k-tlsmode").options)

    test.text_input(key="k-user").input("analyst").run()
    test.text_input(key="k-host").input("a.corp:27017,b.corp:27018").run()
    assert _result(test)[0]["url"] == (
        "mongodb://analyst@a.corp:27017,b.corp:27018/sales"
    )
    test.text_input(key="k-host").input("shop.abc.mongodb.net").run()
    test.checkbox(key="k-srv").check().run()
    assert _result(test)[0]["url"] == (
        "mongodb+srv://analyst@shop.abc.mongodb.net/sales"
    )
    test.selectbox(key="k-signin-mongodb").select("aws").run()
    assert _result(test)[0]["cloud_auth"] == {"provider": "aws"}


def test_editing_a_mongodb_source_keeps_its_kind_of_address():
    from datalyst.connectors.connection import ConnectionSettings, describe

    for url in (
        "mongodb+srv://u:p@shop.abc.mongodb.net/sales",
        "mongodb://u:p@a:27017,b:27018/sales?replicaSet=rs0",
    ):
        current = describe(ConnectionSettings(url=url))
        assert _result(_form(current))[0]["url"] == url.replace(":p@", "@")
