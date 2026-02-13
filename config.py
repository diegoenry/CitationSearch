"""Software definitions, DOIs, OpenAlex IDs, and comparison groups."""

from dataclasses import dataclass, field


@dataclass
class Paper:
    doi: str
    openalex_id: str | None  # None = resolve at runtime
    year: int
    short_title: str


@dataclass
class Software:
    name: str
    group: str  # "md_engine" or "viz_tool"
    papers: list[Paper]
    color: str  # Hex color for consistent charts


# --- MD Engines ---

NAMD = Software(
    name="NAMD",
    group="md_engine",
    papers=[
        Paper(
            doi="10.1002/jcc.20289",
            openalex_id="W2150981663",
            year=2005,
            short_title="Scalable molecular dynamics with NAMD",
        ),
        Paper(
            doi="10.1063/5.0014475",
            openalex_id=None,
            year=2020,
            short_title="NAMD goes quantum",
        ),
    ],
    color="#1f77b4",
)

GROMACS = Software(
    name="GROMACS",
    group="md_engine",
    papers=[
        Paper(
            doi="10.1016/j.softx.2015.06.001",
            openalex_id="W1031578623",
            year=2015,
            short_title="High performance molecular simulations through multi-level parallelism",
        ),
        Paper(
            doi="10.1016/0010-4655(95)00042-E",
            openalex_id=None,
            year=1995,
            short_title="GROMACS: A message-passing parallel MD implementation",
        ),
    ],
    color="#ff7f0e",
)

AMBER = Software(
    name="AMBER",
    group="md_engine",
    papers=[
        Paper(
            doi="10.1002/jcc.20290",
            openalex_id="W2118233996",
            year=2005,
            short_title="The Amber biomolecular simulation programs",
        ),
    ],
    color="#2ca02c",
)

OPENMM = Software(
    name="OpenMM",
    group="md_engine",
    papers=[
        Paper(
            doi="10.1371/journal.pcbi.1005659",
            openalex_id="W2949223833",
            year=2017,
            short_title="OpenMM 7",
        ),
    ],
    color="#d62728",
)

LAMMPS = Software(
    name="LAMMPS",
    group="md_engine",
    papers=[
        Paper(
            doi="10.1016/j.cpc.2021.108171",
            openalex_id="W3201073812",
            year=2022,
            short_title="LAMMPS - a flexible simulation tool",
        ),
        Paper(
            doi="10.1006/jcph.1995.1039",
            openalex_id="W2019465613",
            year=1995,
            short_title="Fast parallel algorithms for short-range MD",
        ),
    ],
    color="#9467bd",
)

TINKER_HP = Software(
    name="Tinker-HP",
    group="md_engine",
    papers=[
        Paper(
            doi="10.1039/C7SC04531J",
            openalex_id="W2769162782",
            year=2018,
            short_title="Tinker-HP: massively parallel molecular dynamics",
        ),
    ],
    color="#8c564b",
)

# --- Visualization Tools ---

VMD = Software(
    name="VMD",
    group="viz_tool",
    papers=[
        Paper(
            doi="10.1016/0263-7855(96)00018-5",
            openalex_id="W2029667189",
            year=1996,
            short_title="VMD: Visual molecular dynamics",
        ),
    ],
    color="#e377c2",
)

CHIMERAX = Software(
    name="ChimeraX",
    group="viz_tool",
    papers=[
        Paper(
            doi="10.1002/pro.3235",
            openalex_id="W2734356283",
            year=2018,
            short_title="UCSF ChimeraX",
        ),
    ],
    color="#7f7f7f",
)

CHIMERA = Software(
    name="Chimera",
    group="viz_tool",
    papers=[
        Paper(
            doi="10.1002/jcc.20084",
            openalex_id="W2132629607",
            year=2004,
            short_title="UCSF Chimera",
        ),
    ],
    color="#bcbd22",
)

PYMOL = Software(
    name="PyMOL",
    group="viz_tool",
    papers=[
        Paper(
            doi=None,
            openalex_id="W255996521",
            year=2002,
            short_title="The PyMOL Molecular Graphics System",
        ),
    ],
    color="#17becf",
)

VTX = Software(
    name="VTX",
    group="viz_tool",
    papers=[
        Paper(
            doi="10.1093/bioinformatics/btaf295",
            openalex_id="W4410313413",
            year=2025,
            short_title="VTX: real-time visualization",
        ),
    ],
    color="#aec7e8",
)

# --- Comparison Groups ---

MD_ENGINES: list[Software] = [NAMD, GROMACS, AMBER, OPENMM, LAMMPS, TINKER_HP]
VIZ_TOOLS: list[Software] = [VMD, CHIMERAX, CHIMERA, PYMOL, VTX]
ALL_SOFTWARE: list[Software] = MD_ENGINES + VIZ_TOOLS

# Lookup by name
SOFTWARE_BY_NAME: dict[str, Software] = {sw.name: sw for sw in ALL_SOFTWARE}

def earliest_pub_year(software_name: str) -> int:
    """Return the earliest publication year for a software's papers.

    Checks the database first (for user-added papers), falls back to config.
    """
    try:
        from data_access import get_db
        year = get_db().get_earliest_year(software_name)
        if year and year > 0:
            return year
    except Exception:
        pass
    sw = SOFTWARE_BY_NAME.get(software_name)
    if sw:
        return min(p.year for p in sw.papers)
    return 0


# Group_by fields used for aggregation queries
AGGREGATION_FIELDS = [
    "publication_year",
    "authorships.institutions.id",
    "authorships.author.id",
    "primary_topic.id",
    "authorships.institutions.country_code",
    "open_access.oa_status",
    "type",
    "funders.id",
    "primary_location.source.id",
]

# OpenAlex funder IDs → short display names
FUNDER_SHORT_NAMES: dict[str, str] = {
    "F4320332161": "NIH",
    "F4320306076": "NSF",
    "F4320332317": "DOE",
    "F4320320002": "ERC",
    "F4320320001": "European Commission",
    "F4320334674": "DFG",
    "F4320333990": "NSFC",
    "F4320334998": "UKRI",
    "F4320335055": "JSPS",
    "F4320332996": "CIHR",
    "F4320332997": "NSERC",
    "F4320333032": "SNSF",
    "F4320306084": "ANR",
}
