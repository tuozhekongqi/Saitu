# Inventory API reference
Run `python app.py`; listens on 127.0.0.1:18080. GET /inventory returns stock. POST /events takes an ID and integer delta; exact replay is idempotent, different delta for same ID conflicts, overdrafts are rejected. Each evaluation case starts a fresh server. Public synthetic task, not a competition result.
