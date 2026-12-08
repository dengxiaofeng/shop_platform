from app.services.crawler_adapters import discover_crawler_targets


class _Source:
    code = "url"
    name = "demo"
    allowed_domains = ["demo.example.com"]


def test_discover_targets_unique_per_job():
    first = discover_crawler_targets(_Source(), job_id=1)
    second = discover_crawler_targets(_Source(), job_id=2)
    assert len(first) == 3
    assert first != second
    assert "/job/1/" in first[0]
    assert "/job/2/" in second[0]