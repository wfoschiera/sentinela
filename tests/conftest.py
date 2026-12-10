"""Tests run offline and never read a real .env: point sentinela.config at an empty file before anything imports it."""

import os

os.environ["SENTINELA_ENV"] = os.devnull
