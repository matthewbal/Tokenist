import pytest

from packages.core.auth import CampaignSeedDenied, authorize_seed


def test_campaign_seed_authorization_is_explicit_boundary_input():
    assert authorize_seed(20, {}) == 20
    assert authorize_seed(21, {"TOKENIST_CAMPAIGN": "1"}) == 21
    with pytest.raises(CampaignSeedDenied):
        authorize_seed(21, {})
    with pytest.raises(CampaignSeedDenied):
        authorize_seed(21, {"TOKENIST_CAMPAIGN": "true"})
