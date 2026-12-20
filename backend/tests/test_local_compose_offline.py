"""The local install's parts never ask for names outside the stack (PLAN 5 B)."""
from pathlib import Path

import yaml

COMPOSE = Path(__file__).parents[2] / "deploy/local/docker-compose.yml"


def test_every_part_has_no_search_domains():
    services = yaml.safe_load(COMPOSE.read_text())["services"]
    missing = [name for name, part in services.items() if part.get("dns_search") != "."]
    assert services and not missing, missing
