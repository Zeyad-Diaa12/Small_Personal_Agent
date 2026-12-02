# runtime/

The local model runtime: supervising `llama-server` (`llama.py`), detecting the hardware and
suggesting model setups, with each model's vision projector and its memory cost (`profiles.py`),
and downloading model files the user asked for, checked against their SHA-256 (`downloads.py`,
ADR-0030).
