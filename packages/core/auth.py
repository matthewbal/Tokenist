from collections.abc import Mapping


class CampaignSeedDenied(ValueError):
    pass


def authorize_seed(seed: int, environment: Mapping[str, str], *, development_max: int = 20) -> int:
    """Validate a user-provided seed at a CLI or harness boundary."""
    if seed < 0:
        raise ValueError("seed must be non-negative")
    if seed > development_max and environment.get("TOKENIST_CAMPAIGN") != "1":
        raise CampaignSeedDenied(
            f"seed {seed} is campaign-only; set TOKENIST_CAMPAIGN=1 at the entry boundary"
        )
    return seed
