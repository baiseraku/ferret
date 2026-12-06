"""Optional quota collection and cache policy for an Agent."""

from dataclasses import replace


class QuotaComponent:
    def __init__(self, agent):
        self.agent = agent

    quota_order = 100
    quota_timeout = 15.0
    quota_cache_ttl = 300
    require_live_verification = False
    empty_message = "暂无额度数据"
    legacy_quota_sources = ()
    legacy_credential_sources = ()

    @property
    def quota_id(self):
        return self.agent.id

    @property
    def quota_title(self):
        return self.agent.display_name

    def collect_quota(self, home, env, now=None):
        raise NotImplementedError

    def credential_changed(self, card, home, env):
        return False

    def profile_state(self, home, env, now=None):
        return None

    def cache_profile_valid(self, cached_card, meta_entry, cache_digest, home, env, now=None):
        return True

    def error_message(self, error_code):
        return None

    def convert_legacy_quota(self, data, source, error_code):
        return None

    def decorate_payload(self, payload, source, error_code):
        return payload

    def quota_presentation(self, source, error_code):
        return {}

    def normalize_quota(self, outcome):
        from quota.cache import Outcome

        if not isinstance(outcome, Outcome):
            return Outcome(status="error", error_code="runner_failed")
        if outcome.data is None:
            return outcome
        converted = self.convert_legacy_quota(outcome.data, outcome.source, outcome.error_code)
        if converted is None:
            return replace(outcome, status="error", error_code="invalid_response", data=None)
        return replace(outcome, data=None, payload=converted["payload"], plan=converted.get("plan"))


def credential_modified(card, path):
    from quota.cache import parse_time

    sampled = parse_time(card.get("sampledAt")) if card else None
    if path is None or sampled is None:
        return False
    try:
        return path.stat().st_mtime > sampled.timestamp()
    except OSError:
        return True


def profile_matches(state, meta_entry, digest):
    return (state is not None and isinstance(meta_entry, dict) and digest is not None
            and meta_entry.get("snapshotDigest") == digest
            and all(meta_entry.get(key) == value for key, value in state.items()))
