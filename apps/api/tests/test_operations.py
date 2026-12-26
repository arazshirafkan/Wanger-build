"""Virus scanning and metrics, against a scanner that speaks clamd's real protocol."""

import socketserver
import threading

import pytest

EICAR = rb"X5O!P%@AP[4\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"


@pytest.fixture
def clamd(settings):
    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            assert self.rfile.read(10) == b"zINSTREAM\0"
            data = b""
            while size := int.from_bytes(self.rfile.read(4), "big"):
                data += self.rfile.read(size)
            if b"EICAR" in data:
                self.wfile.write(b"stream: Eicar-Test-Signature FOUND\0")
            elif b"too big" in data:
                self.wfile.write(b"INSTREAM size limit exceeded. ERROR\0")
            else:
                self.wfile.write(b"stream: OK\0")

    with socketserver.ThreadingTCPServer(("127.0.0.1", 0), Handler) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        settings.antivirus_host, settings.antivirus_port = server.server_address
        yield settings
        server.shutdown()


def upload(api, task, content, expect):
    return api.p("POST", "/attachments", expect=expect, files={"file": ("note.txt", content)},
                 data={"entity_type": "tasks", "entity_id": task})


def test_infected_files_are_never_stored(world, clamd):
    a = world.owner
    task = a.new("tasks", title="x")["id"]
    assert upload(a, task, EICAR, 422)["error"]["code"] == "malware"
    upload(a, task, b"harmless " * 100_000, 201)
    assert upload(a, task, b"too big", 503)["error"]["code"] == "scanner_unavailable"
    assert a.o("GET", "/integrations")["antivirus"]
    assert len(a.p("GET", f"/attachments?entity_type=tasks&entity_id={task}")) == 1


def test_uploads_wait_when_the_scanner_is_down(world, settings):
    settings.antivirus_host, settings.antivirus_port = "127.0.0.1", 9  # nothing listens here
    task = world.owner.new("tasks", title="x")["id"]
    assert upload(world.owner, task, b"fine", 503)["error"]["code"] == "scanner_unavailable"


def test_metrics_need_a_token_and_carry_no_ids(world, settings):
    http, path = world.owner.http, "/api/v1/metrics"
    assert http.get(path).status_code == 404
    settings.metrics_token = "m" * 32
    assert http.get(path, headers={"Authorization": "Bearer wrong"}).status_code == 404
    world.owner.p("GET", "/tasks")
    body = http.get(path, headers={"Authorization": "Bearer " + "m" * 32}).text
    assert 'route="/orgs/{org_id}/projects/{project_id}/tasks"' in body
    assert 'wanger_queue_size{queue="emails",status="pending"}' in body and world.owner.org not in body
