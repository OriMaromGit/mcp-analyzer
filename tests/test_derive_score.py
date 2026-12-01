from mcp_analyzer.derive import derive_rows, query_terms
from mcp_analyzer.score import judge, need_scores, noise


def test_query_terms():
    assert query_terms("A silent keyboard for the office, silent!") == ["silent", "keyboard", "office"]


def test_derive_rows_keeps_no_text():
    body = {"products": [{"id": "p1", "title": "Silent Mechanical Keyboard", "description": {"plain": "great for office"},
                          "variants": [{"seller": {"domain": "a.com"}, "price": {"amount": 1, "currency": "EUR"}}]}]}
    [r] = derive_rows(body, "silent office keyboard")
    assert r == {"rank": 1, "product_id": "p1", "seller_domain": "a.com", "usd": False,
                 "title_terms": ["silent", "keyboard"], "desc_terms": ["office"]}


def test_need_scores():
    probes = [["a", "b"] + [f"x{i}" for i in range(8)] + ["c"],  # c at rank 11 = near miss
              ["b", "a", "a"]]
    s = need_scores(probes)
    assert s["a"]["presence"] == 1.0 and s["a"]["mean_rank"] == 1.5
    assert s["c"]["presence"] == 0 and s["c"]["near_miss"] == 0.5
    assert abs(s["a"]["share"] - 2 / 12) < 1e-9


def test_noise_and_judge():
    same = [["a", "b", "c"]] * 3
    assert noise(same) == {"churn": 0.0, "rank_sd": 0.0}
    n = noise([["a", "b"], ["b", "c"]])
    assert n["churn"] > 0
    assert judge(0.2, 0.5, 0.1) == (0.3, "supported")
    assert judge(0.2, 0.25, 0.1)[1] == "inconclusive"
