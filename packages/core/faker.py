import random

from faker import Faker

from .determinism import namespace_seed

_ADJECTIVES = ("Amber", "Bright", "Cobalt", "Evergreen", "Nimbus", "Quiet", "Silver", "Swift")
_PRODUCTS = ("Arc", "Beacon", "Console", "Drive", "Hub", "Panel", "Relay", "Station")
_SERVICES = ("Billing", "Catalog", "Checkout", "Identity", "Messaging", "Search", "Shipping", "Support")


def english_faker(seed: int, namespace: str = "entities") -> Faker:
    fake = Faker("en_US")
    fake.seed_instance(namespace_seed(seed, f"faker:{namespace}"))
    return fake


def product_name(seed: int, namespace: str = "product") -> str:
    rng = random.Random(namespace_seed(seed, namespace))
    return f"{rng.choice(_ADJECTIVES)} {rng.choice(_PRODUCTS)} {rng.randint(2, 99)}"


def service_name(seed: int, namespace: str = "service") -> str:
    rng = random.Random(namespace_seed(seed, namespace))
    return f"{rng.choice(_ADJECTIVES)} {rng.choice(_SERVICES)}"
