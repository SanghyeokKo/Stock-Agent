"""[패치] stock-agent/brokers/factory.py 를 이 내용으로 교체.

변경: 시세용/주문용 분리 (설계서 v2 §1). 기존 get_broker()는 호환용 유지.
.env 추가:  QUOTE_BROKER_PROVIDER=kis  /  ORDER_BROKER_PROVIDER=kis
config.py Settings에 두 필드 추가 필요 (기존 BROKER_PROVIDER 폴백 포함).
"""
import os
from functools import lru_cache
from typing import Dict, Type

from config import settings
from brokers.base import BrokerClient
from brokers.mock import MockBrokerClient
from brokers.kis import KISBrokerClient

_REGISTRY: Dict[str, Type[BrokerClient]] = {
    "mock": MockBrokerClient,
    "kis": KISBrokerClient,
    # "toss": TossBrokerClient,   # Phase 2 시세 분산 시 이 한 줄 등록
}


def _resolve(name: str) -> BrokerClient:
    if name not in _REGISTRY:
        raise ValueError(f"알 수 없는 provider '{name}'. 사용 가능: {list(_REGISTRY)}")
    return _REGISTRY[name]()


def _env(key: str) -> str:
    # settings에 필드가 없어도 동작하도록 os.getenv 폴백
    return (getattr(settings, key, None) or os.getenv(key)
            or getattr(settings, "BROKER_PROVIDER", "mock")).lower()


@lru_cache(maxsize=1)
def get_quote_broker() -> BrokerClient:
    """시세 조회용 — 장 시작 트래픽 분산을 위해 toss/mock으로 교체 가능."""
    return _resolve(_env("QUOTE_BROKER_PROVIDER"))


@lru_cache(maxsize=1)
def get_order_broker() -> BrokerClient:
    """주문/잔고용 — 모의투자 제약상 KIS 고정 권장."""
    return _resolve(_env("ORDER_BROKER_PROVIDER"))


@lru_cache(maxsize=1)
def get_broker() -> BrokerClient:
    """[호환] Phase 1 코드용. 신규 코드는 위 두 함수를 사용할 것."""
    return get_quote_broker()
