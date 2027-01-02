"""Fault injection and loopback-only routing for a real Relay worker process."""

import os
import runpy
import signal
import socket
import sys
from pathlib import Path

from notification_collector import delivery, processing, reprocessing, retention

folder = Path(os.environ["TEST_CONTROL"])
pid = str(os.getpid())


def dial(host, port):
    assert host == "localhost" and port == int(os.environ["TEST_RECEIVER"])
    (folder / "sending").write_text(pid)
    return socket.create_connection(("127.0.0.1", port), timeout=5)


def pause_once(name):
    if not (folder / name).exists():
        return False
    try:
        with (folder / (name + ".owner")).open("x") as file:
            file.write(pid)
    except FileExistsError:
        return False
    os.kill(os.getpid(), signal.SIGSTOP)
    return True


def instrument(module, name):
    compute, step = module.process, module.step
    resumed = False

    def pause_after_compute(*args, **kwargs):
        nonlocal resumed
        result = compute(*args, **kwargs)
        if pause_once(name):
            resumed = True
            return {"status": "success", "values": {"number": "stale"}}
        return result

    def observed_step(path):
        result = step(path)
        if resumed:
            (folder / (name + ".returned")).touch()
        return result

    module.process, module.step = pause_after_compute, observed_step


delete = retention.delete_rows


def observed_delete(*args):
    pause_once("cleanup")
    delete(*args)
    (folder / ("ready-" + pid)).touch()


instrument(processing, "new")
instrument(reprocessing, "past")
retention.delete_rows = observed_delete
if (folder / "frequent-cleanup").exists():
    retention.INTERVAL = 0.5
delivery.dial = dial
sys.argv = ["notification_collector", "worker"]
runpy.run_module("notification_collector", run_name="__main__")
