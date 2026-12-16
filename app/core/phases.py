from enum import Enum


class BookPhase(Enum):
    """Les grandes étapes du travail sur un livre."""

    WORLD_BUILDING = "Univers et planification"
    WRITING = "Écriture"
    EDITING = "Édition"
    SALES = "Ventes"
