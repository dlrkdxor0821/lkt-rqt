from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class Field:
    name: str
    kind: type
    label: str
    low: Optional[float] = None
    high: Optional[float] = None
    step: Optional[float] = None
    decimals: int = 6
    editable: bool = True
    note: str = ''
    show_kmh: bool = False
