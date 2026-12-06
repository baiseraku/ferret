"""Registry-backed helpers for quota migration tests."""

from quota import cache

QUOTAS = cache.quota_adapters()
CARD_IDS = tuple(QUOTAS)


def write_fixture(path, snapshot):
    cache.write_bytes(path, cache.serialize(snapshot))
