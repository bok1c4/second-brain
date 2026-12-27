"""`python -m sb`: pokreće panel samo na 127.0.0.1, na portu iz SB_PORT (podrazumevano 8700)."""
from __future__ import annotations

import os

import uvicorn

from sb.config import load_settings


def main() -> None:
    # Otvoren panel drži vezu toka transkripta; pri gašenju se na nju čeka najviše 2 s,
    # da restart servisa usred poziva traje sekunde, a ne minut i po.
    uvicorn.run("sb.app:app", host="127.0.0.1", port=load_settings(os.environ).port,
                timeout_graceful_shutdown=2)


if __name__ == "__main__":
    main()
