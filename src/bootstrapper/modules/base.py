from abc import ABC, abstractmethod
from typing import Dict, List

from bootstrapper.context import Context


class Module(ABC):
    name = "base"

    def enabled(self, ctx: Context) -> bool:
        return True

    def drift(self, ctx: Context, check_data: Dict) -> bool:
        return False

    @abstractmethod
    def check(self, ctx: Context) -> Dict:
        raise NotImplementedError

    @abstractmethod
    def plan(self, ctx: Context, check_data: Dict) -> List[str]:
        raise NotImplementedError

    @abstractmethod
    def apply(self, ctx: Context, check_data: Dict) -> List[str]:
        raise NotImplementedError

    @abstractmethod
    def rollback(self, ctx: Context, snapshot_id: str) -> List[str]:
        raise NotImplementedError

    def rollback_safe(self, ctx: Context, snapshot_id: str) -> bool:
        return True
