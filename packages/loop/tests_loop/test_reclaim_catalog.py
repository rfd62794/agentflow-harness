from agentflow_loop import reclaim_classify as rc


def test_the_shipped_catalog_loads_and_classifies():
    catalog = rc.load_catalog()
    assert catalog
    for app in catalog:
        assert app["id"] and app["exes"]
        assert app["auto_ok"] is False
    rows = [{"pid": 10, "ppid": 0, "name": catalog[0]["exes"][0], "rss_mb": 1.0}]
    assert [g["app"] for g in rc.classify(rows, catalog)] == [catalog[0]["id"]]
