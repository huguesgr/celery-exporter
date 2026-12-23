import copy
import socket
import threading
import time

import pytest
from celery import Celery

from .exporter import Exporter, transform_option_value


def test_transform_option_value():
    test_cases = [
        {"input": "1423", "expected": 1423},
        {"input": '{"password": "pass"}', "expected": {"password": "pass"}},
        {
            "input": '{invalid_json: "value"}',
            "expected": '{invalid_json: "value"}',
        },
        {"input": "my_master", "expected": "my_master"},
    ]

    for case in test_cases:
        assert transform_option_value(case["input"]) == case["expected"]


def test_each_event_resets_the_time_since_the_last_event():
    exporter = Exporter()
    exporter.last_event_received = time.monotonic() - 600
    events = []
    handler = exporter.record_event_time(events.append)

    handler({"type": "worker-heartbeat"})

    assert events == [{"type": "worker-heartbeat"}]
    assert exporter.seconds_since_last_event() < 1


class HalfOpenProxy:  # pylint: disable=too-few-public-methods
    """TCP proxy that can stop forwarding its connections without closing them."""

    def __init__(self, port):
        self.target = ("localhost", port)
        self.server = socket.create_server(("localhost", 0))
        self.port = self.server.getsockname()[1]
        self.generation = 0
        threading.Thread(target=self._accept, daemon=True).start()

    def drop_connections(self):
        self.generation += 1

    def _accept(self):
        while True:
            client, _ = self.server.accept()
            broker = socket.create_connection(self.target)
            for source, dest in ((client, broker), (broker, client)):
                threading.Thread(
                    target=self._forward,
                    args=(source, dest, self.generation),
                    daemon=True,
                ).start()

    def _forward(self, source, dest, generation):
        while data := source.recv(65536):
            if generation == self.generation:
                dest.sendall(data)


def wait_until(condition, timeout=15):
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.1)


def test_receives_events_again_after_a_half_open_connection(
    broker, celery_config, exporter_cfg_defaults, find_free_port, mocker
):
    if broker != "redis":
        pytest.skip("the proxy forwards to Redis")
    proxy = HalfOpenProxy(6379)
    cfg = copy.deepcopy(exporter_cfg_defaults)
    cfg.update(
        broker_url=f"redis://localhost:{proxy.port}/",
        port=find_free_port(),
        event_timeout=2,
        retry_interval=1,
    )
    exporter = Exporter()
    events = []
    mocker.patch.object(exporter, "track_worker_heartbeat", events.append)
    threading.Thread(target=exporter.run, args=(cfg,), daemon=True).start()
    app = Celery(broker=celery_config["broker_url"])

    with app.connection() as connection:
        dispatcher = app.events.Dispatcher(connection, hostname="worker@host")

        def event_arrives():
            dispatcher.send("worker-heartbeat")
            return bool(events)

        wait_until(event_arrives)
        proxy.drop_connections()
        time.sleep(0.5)
        events.clear()

        wait_until(event_arrives)
