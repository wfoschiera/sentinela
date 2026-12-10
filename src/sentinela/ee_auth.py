import os

import ee

from sentinela import config  # loads .env


def iniciar(projeto: str | None = None) -> None:
    """Initialize Earth Engine on your noncommercial Cloud project (EE_PROJECT by default).

    First time on a machine, log in once as the README shows (it saves only ~/.config/earthengine/credentials).
    """
    projeto = projeto or os.environ.get("EE_PROJECT")
    if not projeto:
        raise RuntimeError(f"Set EE_PROJECT in {config.ENV} (see .env.example) or pass projeto=...")
    ee.Initialize(project=projeto)
