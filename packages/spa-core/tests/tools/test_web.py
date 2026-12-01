"""Web tools never reach local or private addresses."""

from __future__ import annotations

import pytest


@pytest.mark.parametrize(
    "url", ["http://127.0.0.1:8080/", "http://localhost/", "http://192.168.1.1/", "http://[::1]/",
            "http://169.254.169.254/latest/meta-data", "file:///C:/Windows/win.ini"],
)  # fmt: skip
def test_fetch_refuses_local_and_private_addresses(tools, url: str) -> None:
    from spa_core.tools import ToolFailed

    with pytest.raises(ToolFailed):
        tools["fetch_url"].run({"url": url})
