import json
import pathlib

import httpx
import pytest

from app import main

DATA = pathlib.Path(__file__).parent / "data"


@pytest.fixture
def night0():
    return json.loads((DATA / "night0.json").read_text(encoding="utf-8"))


@pytest.fixture
def client():
    main.registry.sessions.clear()
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://t")
