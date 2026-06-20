from abc import ABC, abstractmethod


class Discoverer(ABC):


    @abstractmethod
    def discover_path(self, path: str, recursive: bool = True) -> list:
        pass

    @abstractmethod
    def discover_meta_data(self, path: str) -> list[dict]:
        pass

