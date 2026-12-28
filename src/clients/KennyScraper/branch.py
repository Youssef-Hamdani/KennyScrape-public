"""Known Kenny branch IDs used by inventory URL filters and persistence."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Branch:
    """Kenny branch display name plus the source branch ID used in URLs."""

    name: str
    id: int


AJAX = Branch("Ajax", 1655615)
BARRIE = Branch("Barrie", 9176481)
CORNWALL = Branch("Cornwall", 1576848)
DRUMMONDVILLE = Branch("Drummondville", 1457180)
ELMSDALE = Branch("Elmsdale", 1457181)
GATINEAU = Branch("Gatineau", 1457182)
HAMILTON = Branch("Hamilton", 1457183)
LAPRAIRIE = Branch("LaPrairie", 1457184)
LAVAL = Branch("Laval", 1457185)
LEVIS = Branch("Levis", 1457186)
LONDON = Branch("London", 1457187)
MONCTON = Branch("Moncton", 1457188)
MONTREAL = Branch("Montreal", 1457189)
NEWMARKET = Branch("Newmarket", 1457190)
NORTHBAY = Branch("NorthBay", 1457191)
OTTAWA = Branch("Ottawa", 1457192)
PETERBOROUGH = Branch("Peterborough", 1457193)
ROUYN_NORANDA = Branch("Rouyn-Noranda", 1457194)
SAGUENAY = Branch("Saguenay", 1457195)
SHERBROOKE = Branch("Sherbrooke", 1457196)
ST_AUGUSTIN = Branch("St-Augustin", 1457197)
ST_CATHARINES = Branch("St-Catharines", 1457198)
ST_LAZARE = Branch("St-Lazare", 1457199)
ST_SOPHIE = Branch("St-Sophie", 1457200)
SUDBURY = Branch("Sudbury", 1457201)
TROIS_RIVIERES = Branch("Trois-RiviÃ¨res", 1457202)
WINDSOR = Branch("Windsor", 1656964)


BRANCHES = {
    branch.name: branch
    for branch in [
        AJAX,
        BARRIE,
        CORNWALL,
        DRUMMONDVILLE,
        ELMSDALE,
        GATINEAU,
        HAMILTON,
        LAPRAIRIE,
        LAVAL,
        LEVIS,
        LONDON,
        MONCTON,
        MONTREAL,
        NEWMARKET,
        NORTHBAY,
        OTTAWA,
        PETERBOROUGH,
        ROUYN_NORANDA,
        SAGUENAY,
        SHERBROOKE,
        ST_AUGUSTIN,
        ST_CATHARINES,
        ST_LAZARE,
        ST_SOPHIE,
        SUDBURY,
        TROIS_RIVIERES,
        WINDSOR,
    ]
}


# Map Kenny's display branch name back to a known Branch object.
def StrToBranch(branch_name: str | None) -> Branch | None:
    if branch_name is None:
        return None

    return BRANCHES.get(branch_name)
