from datetime import UTC

from packages.core.determinism import frozen_utc_timestamp, namespace_rng
from packages.core.faker import english_faker, product_name, service_name


def test_namespaces_are_stable_and_independent():
    assert namespace_rng(7, "data").getstate() == namespace_rng(7, "data").getstate()
    assert [namespace_rng(7, "data").random() for _ in range(2)] != [
        namespace_rng(7, "tasks").random() for _ in range(2)
    ]


def test_timestamp_and_names_are_stable():
    assert frozen_utc_timestamp(12) == frozen_utc_timestamp(12)
    assert frozen_utc_timestamp(12).tzinfo is UTC
    assert english_faker(3).name() == english_faker(3).name()
    assert product_name(3) == product_name(3)
    assert service_name(3) == service_name(3)
