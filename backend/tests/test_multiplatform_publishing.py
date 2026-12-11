from types import SimpleNamespace

import pytest

from app.services.publishing import product_shelf_actions


@pytest.mark.parametrize('lifecycle,status,expected', [
    ('available', 'selling', (True, True)),
    ('available', 'offline', (True, False)),
    ('available', None, (True, False)),
    ('sold', 'selling', (False, False)),
    ('sold', 'offline', (False, False)),
])
def test_channel_listing_does_not_block_other_channels(lifecycle, status, expected):
    product = SimpleNamespace(lifecycle_status=lifecycle, archived_at=None)
    assert product_shelf_actions(product, status) == expected
