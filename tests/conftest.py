import pytest

from onboarding_agent.datagen.truth import synthetic_pool


@pytest.fixture(scope="session")
def pool():
    """A small fully fake clean pool: tests don't need the 45 MB download."""
    return synthetic_pool(n_customers=400, n_orders=2500, seed=7)
