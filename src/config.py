"""Project-wide settings. Edit weights here to test how sensitive results are."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
PROCESSED = ROOT / "data" / "processed"
OUTPUTS = ROOT / "outputs"

# Year of census data
YEAR = 2023

# County FIPS (state 12 = Florida)
STATE_FIPS = "12"
COUNTIES = {"Miami-Dade": "086", "Broward": "011"}

# Projected CRS for area calculations: NAD83 / Florida East (ftUS)
AREA_CRS = "EPSG:2236"
WEB_CRS = "EPSG:4326"

# FEMA NFHL: "Flood Hazard Zones" layer
NFHL_URL = "https://hazards.fema.gov/arcgis/rest/services/public/NFHL/MapServer/28/query"
NFHL_PAGE_SIZE = 250 
NFHL_MIN_PAGE_SIZE = 10

# OpenFEMA NFIP claims (v3 — v2's FimaNfipClaims was retired; v3 renamed it NfipClaims
# and replaced the censusTract field with a 12-digit block-group censusGeoid)
OPENFEMA_CLAIMS_URL = "https://www.fema.gov/api/open/v3/NfipClaims"

# Sea-level-rise screening scenarios (feet above the NAVD88 datum)
SLR_SCENARIOS_FT = [1, 2, 3]
FT_TO_M = 0.3048
DEM_RESOLUTION_M = 30

# Weights (each group sums to 1)
EXPOSURE_WEIGHTS = {
    "sfha_share": 0.6,       # FEMA special flood hazard area share
    "low_elev_share": 0.4   # share of tract at/below +2 ft
}
HISTORY_WEIGHTS = { "claims_rate": 1.00,      # NFIP claims per 1,000 housing units
}
RISK_WEIGHTS = { "exposure": 0.4,
                 "history" : 0.3,
                 "vulnerability": 0.3
}


# Quadrant cutoff on the 0-1 scaled scores. Only exposure and vulnerability are
# split into quadrants (see scoring.label_quadrant) -- history/claims is not an
# axis, so quadrant membership can disagree with the `risk` score it's near.
HIGH_THRESHOLD = 0.5
