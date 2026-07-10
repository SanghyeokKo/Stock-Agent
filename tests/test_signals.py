from strategy.signals import compute_signals, krx_tick_size, round_to_tick

HOLDINGS = [{"symbol": "005930", "name": "삼성전자", "quantity": 10,
             "avg_price": 70000, "current_price": 77000}]
QUOTES = {"005930": {"price": 77000, "change_rate": 1.2},
          "000660": {"price": 250000, "change_rate": -0.5}}
TARGETS = {"005930": 30.0, "000660": 20.0}


def test_weights_and_drift():
    s = compute_signals(HOLDINGS, QUOTES, TARGETS, cash=230_000)
    # 총자산 = 770,000 + 230,000 = 1,000,000
    assert s["portfolio"]["total_asset"] == 1_000_000
    m = s["symbols"]["005930"]
    assert m["weight_pct"] == 77.0
    assert m["drift_pct"] == 47.0            # 77 - 30
    assert m["drawdown_from_avg"] == 10.0    # (77000-70000)/70000
    assert s["symbols"]["000660"]["drift_pct"] == -20.0   # 미보유


def test_tick_size():
    assert krx_tick_size(1500) == 1
    assert krx_tick_size(77000) == 100
    assert krx_tick_size(600000) == 1000
    assert round_to_tick(77123.4, "BUY") == 77100    # 매수 내림
    assert round_to_tick(77123.4, "SELL") == 77200   # 매도 올림
