# integrations tests

Tests for `spa_core.integrations`: MCP servers and computer use through cua-driver. They never
start the real cua-driver; its CLI and tools are faked. `fake_desktop.py` is a window
manager that exists only in the tests; `test_win32_windows.py` asks the real one, on Windows, about
windows it makes itself outside the screen.
