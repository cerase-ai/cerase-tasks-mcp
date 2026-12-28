"""PROJ-3 — cerase-tasks MCP server.

A thin first-party proxy: the board tools forward to the PROJ-2 internal
endpoints over httpx with the internal bearer, with `agent_id` required
(gateway-bound). These tests drive the proxy against a mocked
control-plane via httpx.MockTransport — no real network.
"""
from __future__ import annotations

import json
import os

import httpx
import pytest

os.environ.setdefault("CERASE_CONTROL_PLANE_URL", "http://control-plane.test")
os.environ.setdefault("CERASE_INTERNAL_SECRET", "test-secret")

import server  # noqa: E402


@pytest.fixture(autouse=True)
def _reset_transport():
    server._TRANSPORT = None
    yield
    server._TRANSPORT = None


def _mock(handler):
    server._TRANSPORT = httpx.MockTransport(handler)


def test_create_task_posts_to_add_task_with_agent_bound():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("Authorization")
        seen["body"] = json.loads(request.content)
        return httpx.Response(201, json={"id": "t1", "title": "Answer mail", "status": "todo"})

    _mock(handler)
    out = server._create_task(agent_id="a1", title="Answer mail")

    assert seen["url"].endswith("/api/internal/task-board/tasks")
    assert seen["auth"] == "Bearer test-secret"
    assert seen["body"]["agent_id"] == "a1"
    assert seen["body"]["title"] == "Answer mail"
    assert out["id"] == "t1"


def test_create_task_forwards_project_as_name_not_project_id():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return httpx.Response(201, json={"id": "t2"})

    _mock(handler)
    server._create_task(agent_id="a1", title="x", project="p9", phase="research")
    assert seen["body"]["project"] == "p9"
    assert "project_id" not in seen["body"]
    assert seen["body"]["phase"] == "research"


def test_create_task_carries_a_description_when_one_is_given():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return httpx.Response(201, json={"id": "t3"})

    _mock(handler)
    server._create_task(
        agent_id="a1",
        title="Answer the Rossi mail",
        description="Quotation for 40 units, they asked for delivery before the 30th.",
    )
    assert seen["body"]["description"].startswith("Quotation for 40 units")


def test_create_task_omits_description_rather_than_sending_null():
    # The endpoint takes `nullable`, so a null would be accepted and stored as
    # one. Omitting the key keeps a task created without a description
    # byte-identical to every task created before the parameter existed.
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return httpx.Response(201, json={"id": "t4"})

    _mock(handler)
    server._create_task(agent_id="a1", title="x")
    assert "description" not in seen["body"]


def test_create_task_tool_passes_the_description_through():
    # The decorated tool is what the model calls, and it is a separate
    # signature from the function under test above: a parameter added to one
    # and not the other is a tool that advertises a field it drops.
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return httpx.Response(201, json={"id": "t5"})

    _mock(handler)
    server.create_task(agent_id="a1", title="x", description="why this task exists")
    assert seen["body"]["description"] == "why this task exists"


def test_create_task_files_the_card_in_the_status_it_is_given():
    # On 6 October an assistant asked three times for a card in `doing` and got
    # it in `todo` with a hint to call set_status, which it followed only
    # sometimes: the tool had no `status`, and the argument was dropped before
    # it reached the endpoint, which has taken one since the board existed.
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return httpx.Response(201, json={"id": "t6", "status": "doing"})

    _mock(handler)
    out = server.create_task(agent_id="a1", title="Preventivo Magis", status="doing")
    assert seen["body"]["status"] == "doing"
    assert out["status"] == "doing"


def test_create_task_leaves_the_status_to_the_board_when_none_is_given():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return httpx.Response(201, json={"id": "t7", "status": "todo"})

    _mock(handler)
    server.create_task(agent_id="a1", title="x")
    assert "status" not in seen["body"]


def test_set_status_posts_to_status_endpoint():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"id": "t1", "status": "done"})

    _mock(handler)
    out = server._set_status(agent_id="a1", task_id="t1", status="done")
    assert seen["url"].endswith("/api/internal/task-board/tasks/t1/status")
    assert seen["body"] == {"agent_id": "a1", "status": "done"}
    assert out["status"] == "done"


@pytest.mark.parametrize("status", ["waiting", "dropped"])
def test_create_task_tool_passes_waiting_and_dropped_through(status):
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return httpx.Response(201, json={"id": "t8", "status": status})

    _mock(handler)
    out = server.create_task(agent_id="a1", title="Answer the person", status=status)
    assert seen["body"]["status"] == status
    assert out["status"] == status


@pytest.mark.parametrize("status", ["waiting", "dropped"])
def test_set_status_tool_passes_waiting_and_dropped_through(status):
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"id": "t1", "status": status})

    _mock(handler)
    out = server.set_status(agent_id="a1", task_id="t1", status=status)
    assert seen["body"] == {"agent_id": "a1", "status": status}
    assert out["status"] == status


def test_tool_descriptions_name_waiting_and_dropped():
    for tool in (server.create_task, server.set_status):
        doc = tool.__doc__ or ""
        assert "waiting" in doc
        assert "dropped" in doc


def test_create_project_posts_name():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content)
        return httpx.Response(201, json={"id": "p1", "name": "Q3"})

    _mock(handler)
    out = server._create_project(agent_id="a1", name="Q3")
    assert seen["url"].endswith("/api/internal/task-board/projects")
    assert seen["body"] == {"agent_id": "a1", "name": "Q3"}
    assert out["name"] == "Q3"


def test_list_tasks_is_compact_get_with_agent_query():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        assert request.method == "GET"
        return httpx.Response(200, json={
            "tasks": [{"id": "t1", "title": "x", "status": "doing", "phase": None}],
            "recently_closed": [
                {"id": "t0", "title": "y", "status": "done", "project": "General"},
            ],
        })

    _mock(handler)
    out = server._list_tasks(agent_id="a1")
    assert "agent_id=a1" in seen["url"]
    assert out["tasks"][0]["title"] == "x"
    assert out["recently_closed"][0]["status"] == "done"


def test_list_tasks_passes_a_waiting_description_and_recently_closed_through():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={
            "tasks": [
                {
                    "id": "t1",
                    "title": "Answer the Rossi mail",
                    "status": "waiting",
                    "phase": None,
                    "description": "They asked for delivery before the 30th.",
                    "project": "General",
                },
            ],
            "recently_closed": [
                {"id": "t0", "title": "Send the invoice", "status": "dropped", "project": "General"},
            ],
        })

    _mock(handler)
    out = server.list_tasks(agent_id="a1")
    assert out["tasks"][0]["description"] == "They asked for delivery before the 30th."
    assert out["recently_closed"][0]["title"] == "Send the invoice"


def test_list_tasks_description_names_the_waiting_detail_and_recently_closed():
    doc = server.list_tasks.__doc__ or ""
    assert "description" in doc
    assert "recently_closed" in doc


def test_list_tasks_passes_project_id_filter():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        return httpx.Response(200, json={"tasks": []})

    _mock(handler)
    pid = "01890a5d-ac96-774b-bcce-b302099a8057"
    server._list_tasks(agent_id="a1", project=pid)
    assert f"project={pid}" in seen["url"]


def test_list_tasks_passes_a_project_name_through():
    # The name is the form the agent holds — it filed under one. The board
    # resolves an id OR a name under the single `project` key; refusing the
    # name here would put the burden back on the agent to carry an id.
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        return httpx.Response(200, json={"tasks": []})

    _mock(handler)
    server._list_tasks(agent_id="a1", project="Q3 Report")
    assert "project=Q3+Report" in seen["url"] or "project=Q3%20Report" in seen["url"]


def test_list_projects_is_a_get_scoped_to_the_agent():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["method"] = request.method
        return httpx.Response(200, json={"projects": [{"id": "p1", "name": "Q3", "folder": None}]})

    _mock(handler)
    out = server._list_projects(agent_id="a1")
    assert seen["method"] == "GET"
    assert seen["url"].endswith("/api/internal/task-board/projects?agent_id=a1")
    assert out["projects"][0]["name"] == "Q3"


def test_rename_project_posts_the_new_name_to_the_named_project():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"id": "p1", "name": "Q3 Financials"})

    _mock(handler)
    out = server._rename_project(agent_id="a1", project="Q3 Report", name="Q3 Financials")
    assert seen["url"].endswith("/api/internal/task-board/projects/Q3%20Report/rename")
    assert seen["body"] == {"agent_id": "a1", "name": "Q3 Financials"}
    assert out["name"] == "Q3 Financials"


def test_merge_projects_posts_source_and_target():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"id": "p2", "tasks_moved": 3})

    _mock(handler)
    out = server._merge_projects(agent_id="a1", source="Report Q3", into="Q3 Report")
    assert seen["url"].endswith("/api/internal/task-board/projects/merge")
    assert seen["body"] == {"agent_id": "a1", "source": "Report Q3", "into": "Q3 Report"}
    assert out["tasks_moved"] == 3


def test_delete_project_issues_a_delete_carrying_the_agent():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["method"] = request.method
        seen["url"] = str(request.url)
        return httpx.Response(200, json={"deleted": True})

    _mock(handler)
    out = server._delete_project(agent_id="a1", project="Vuoto")
    assert seen["method"] == "DELETE"
    assert "/api/internal/task-board/projects/Vuoto" in seen["url"]
    assert "agent_id=a1" in seen["url"]
    assert out["deleted"] is True


def test_delete_project_surfaces_the_refusal_when_it_still_holds_tasks():
    # The board refuses a non-empty project because the task rows cascade. The
    # agent has to see that refusal, not a generic failure.
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(409, json={"error": "still holds tasks", "tasks": 2})

    _mock(handler)
    with pytest.raises(httpx.HTTPStatusError):
        server._delete_project(agent_id="a1", project="Pieno")


def test_delete_task_issues_a_delete_for_that_task_carrying_the_agent():
    # One task of the assistant's own: the board scopes it by the agent, and the
    # gateway holds the call for approval before it gets here.
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["method"] = request.method
        seen["url"] = str(request.url)
        return httpx.Response(200, json={"deleted": True, "title": "Copia", "project": "Rinnovi"})

    _mock(handler)
    out = server._delete_task(agent_id="a1", task_id="t9")
    assert seen["method"] == "DELETE"
    assert "/api/internal/task-board/tasks/t9" in seen["url"]
    assert "agent_id=a1" in seen["url"]
    assert out == {"deleted": True, "title": "Copia", "project": "Rinnovi"}


def test_delete_task_tool_passes_through():
    _mock(lambda request: httpx.Response(200, json={"deleted": True, "title": "x", "project": None}))
    assert server.delete_task(agent_id="a1", task_id="t9")["deleted"] is True


def test_project_folder_posts_to_the_folder_route():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"folder": "projects/p1", "created": True})

    _mock(handler)
    out = server._project_folder(agent_id="a1", project="Q3 Report")
    assert seen["url"].endswith("/api/internal/task-board/projects/Q3%20Report/folder")
    assert seen["body"] == {"agent_id": "a1"}
    assert out["folder"] == "projects/p1"


@pytest.mark.parametrize("fn,kwargs", [
    (lambda: server._create_task(agent_id="", title="x"), None),
    (lambda: server._set_status(agent_id="", task_id="t", status="done"), None),
    (lambda: server._create_project(agent_id="", name="x"), None),
    (lambda: server._list_tasks(agent_id=""), None),
    (lambda: server._list_projects(agent_id=""), None),
    (lambda: server._rename_project(agent_id="", project="p", name="n"), None),
    (lambda: server._merge_projects(agent_id="", source="a", into="b"), None),
    (lambda: server._delete_project(agent_id="", project="p"), None),
    (lambda: server._project_folder(agent_id="", project="p"), None),
    (lambda: server._delete_task(agent_id="", task_id="t"), None),
])
def test_empty_agent_id_raises(fn, kwargs):
    with pytest.raises(ValueError, match="agent_id"):
        fn()


def test_transport_error_surfaces_cleanly():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"message": "boom"})

    _mock(handler)
    with pytest.raises(httpx.HTTPStatusError):
        server._create_task(agent_id="a1", title="x")


@pytest.mark.parametrize("call,method", [
    (lambda: server.create_task(agent_id="a1", title="x", agent_binding="binding-for-a"), "POST"),
    (lambda: server.list_tasks(agent_id="a1", agent_binding="binding-for-a"), "GET"),
    (lambda: server.delete_task(agent_id="a1", task_id="t1", agent_binding="binding-for-a"), "DELETE"),
])
def test_every_verb_carries_the_agent_binding_header(call, method):
    # The control-plane is refusing the internal routes on the shared bearer
    # alone, so the binding the gateway injects has to travel with the call.
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["method"] = request.method
        seen["binding"] = request.headers.get("X-Cerase-Agent-Binding")
        return httpx.Response(200, json={})

    _mock(handler)
    call()

    assert seen["method"] == method
    assert seen["binding"] == "binding-for-a"


def test_a_call_without_a_binding_sends_no_binding_header():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["binding"] = request.headers.get("X-Cerase-Agent-Binding")
        return httpx.Response(201, json={"id": "t1"})

    _mock(handler)
    server.create_task(agent_id="a1", title="x")

    assert seen["binding"] is None
