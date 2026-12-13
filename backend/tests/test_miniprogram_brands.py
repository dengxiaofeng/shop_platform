from unittest.mock import patch

from app.adapters.miniprogram.adapter import MiniProgramOpenClient


def test_brand_search_preserves_remote_pagination():
    client = MiniProgramOpenClient('https://example.com/api/v1', 'test')
    data = {'list': [{'id': 'chanel', 'name': '香奈儿', 'nameEn': 'Chanel'}], 'hasMore': True}
    with patch.object(client, '_request', return_value=data) as request:
        assert client.list_brands(q='香奈儿', page=2, pageSize=20, enabled='true') == data
    request.assert_called_once_with('GET', '/open/brands', params={
        'q': '香奈儿', 'page': 2, 'pageSize': 20, 'enabled': 'true',
    })
