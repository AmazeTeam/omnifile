from .. import *

class Extractor(ABC):

    @abstractmethod
    def extract(self, path: Path) -> str:
        """Extracts information from the given file and returns it as a string."""
        pass