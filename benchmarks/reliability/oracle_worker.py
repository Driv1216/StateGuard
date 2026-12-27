"""One merchant process for the oracle. It reads JSON commands and answers each one."""

from __future__ import annotations

import asyncio
import importlib
import json
import logging
import os
import sys
import time

import httpx

EXIT_CODE = 77


def replace_function(dotted: str, replacement) -> None:
    """Swap a function in its own module and everywhere it was imported."""

    module_name, _, name = dotted.rpartition(".")
    original = getattr(importlib.import_module(module_name), name)
    wrapped = replacement(original)
    for module in list(sys.modules.values()):
        if getattr(module, "__name__", "").startswith("app"):
            for key, value in list(vars(module).items()):
                if value is original:
                    setattr(module, key, wrapped)


def answer(message: object) -> None:
    print(json.dumps(message), flush=True)


def kill(original):
    def replacement(*args, **kwargs):
        os._exit(EXIT_CODE)

    return replacement


def hold(original):
    def replacement(*args, **kwargs):
        answer("held")
        sys.stdin.readline()
        return original(*args, **kwargs)

    return replacement


def later(clock, seconds):
    return lambda: clock() + seconds


async def send(app, request) -> int:
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://merchant") as client:
        response = await client.post(
            request["path"],
            content=request.get("body"),
            params=request.get("params"),
            headers=request["headers"],
        )
        return response.status_code


def main() -> None:
    logging.disable(logging.CRITICAL)
    sys.path.insert(0, os.getcwd())
    app = importlib.import_module("app.main").app
    answer("ready")
    for line in sys.stdin:
        command = json.loads(line)
        if "kill_at" in command:
            replace_function(command["kill_at"], kill)
        if "hold_at" in command:
            replace_function(command["hold_at"], hold)
        if "wait" in command:
            time.time = later(time.time, command["wait"])
        if "send" in command:
            answer(asyncio.run(send(app, command["send"])))
        elif "count" in command:
            module_name, _, name = command["count"].rpartition(".")
            answer(getattr(importlib.import_module(module_name), name)(command["payment_id"]))
        else:
            answer("ok")


if __name__ == "__main__":
    main()
