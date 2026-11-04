from brain.strategies.base_strategy import BaseStrategy
from brain.strategies.th17_strategy import TH17Strategy
from brain.strategies.th11_strategy import TH11Strategy
from brain.strategies.th8_strategy import TH8Strategy
from brain.strategies.th7_strategy import TH7Strategy
from brain.strategies.th5_strategy import TH5Strategy

def get_strategy(th_level: int) -> BaseStrategy:
    """
    Dynamically resolve and hot-swap the strategy profile for ANY Town Hall level (1 to 18+).
    When a Town Hall finishes upgrading, this automatically evolves to the new tier.
    """
    if th_level >= 15:
        return TH17Strategy()
    elif th_level >= 11:
        return TH11Strategy(th_level=th_level)
    elif th_level >= 8:
        return TH8Strategy()
    elif th_level >= 7:
        return TH7Strategy()
    else:
        return TH5Strategy()
