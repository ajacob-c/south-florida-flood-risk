"""Download helpers for FEMA NFHL, OpenFEMA claims, and Census tracts."""
from __future__ import annotations

import time
from urllib.parse import quote, urlencode

import geopandas as gpd
import pandas as pd
import requests

from . import config


def get_tracts(year: int = 2023) -> gpd.GeoDataFrame:
    """Census tracts for Miami-Dade and Broward (EPSG:4326)."""
    from pygris import tracts

    frames = [
        tracts(state=config.STATE_FIPS, county=fips, year=year, cb=True)
        for fips in config.COUNTIES.values()
    ]
    gdf = pd.concat(frames, ignore_index=True)
    return gpd.GeoDataFrame(gdf[["GEOID", "geometry"]], crs=frames[0].crs).to_crs(config.WEB_CRS)


def fetch_nfhl(
    bbox: tuple[float, float, float, float]
) -> gpd.GeoDataFrame:
    """Page through FEMA NFHL flood hazard zones intersecting a lon/lat bbox.

    page_size is an upper bound, not a fixed size: South Florida's coastal and
    mangrove polygons are vertex-heavy enough that a handful of them make a page
    too big for the service to serialize, causing a 500 or a mid-response
    connection reset regardless of retries. When a page keeps failing, we halve
    its size and retry the same offset (down to min_page_size) rather than
    retrying an identically-sized request that will keep failing the same way.
    geometryPrecision trims coordinates to 5 decimal places (~1 m) to shrink
    payloads generally.
    """
    xmin, ymin, xmax, ymax = bbox
    params = {
        "f": "geojson",
        "where": "1=1",
        "geometry": f"{xmin},{ymin},{xmax},{ymax}",
        "geometryType": "esriGeometryEnvelope",
        "inSR": "4326",
        "spatialRel": "esriSpatialRelIntersects",
        "outFields": "FLD_ZONE,SFHA_TF,ZONE_SUBTY",
        "outSR": "4326",
        "geometryPrecision": 5,
    }
    page_size = config.NFHL_PAGE_SIZE
    min_page_size = config.NFHL_MIN_PAGE_SIZE
    frames = []
    offset = 0
    current_size = page_size
    
    while True:
        r = None
        for attempt in range(3):
            try:
                req_params = {**params, "resultRecordCount": current_size, "resultOffset": offset}
                r = requests.get(config.NFHL_URL, params=req_params, timeout=120)
                r.raise_for_status()
                break
            except requests.exceptions.RequestException:
                r = None
                time.sleep(0.5 * 2**attempt)
        if r is None:
            if current_size <= min_page_size:
                raise RuntimeError(
                    f"NFHL query at offset {offset} keeps failing even at the minimum "
                    f"page size ({min_page_size}); a single feature there may be too large."
                )
            current_size = max(min_page_size, current_size // 2)
            continue
        payload = r.json()
        feats = payload.get("features", [])
        if not feats:
            break
        frames.append(gpd.GeoDataFrame.from_features(feats, crs=config.WEB_CRS))
        offset += len(feats)
        if len(feats) < current_size and not payload.get("exceededTransferLimit"):
            break
        current_size = page_size
    if not frames:
        return gpd.GeoDataFrame(columns=["FLD_ZONE", "SFHA_TF", "geometry"], crs=config.WEB_CRS)
    return pd.concat(frames, ignore_index=True)


def fetch_dem(bbox: tuple[float, float, float, float], resolution: int, dem_path) -> None:
    """Download a USGS 3DEP DEM covering a lon/lat bbox and save it to `dem_path`.

    No-ops if `dem_path` already exists. Note py3dep.get_dem always returns the
    DEM in EPSG:5070 (CONUS Albers) regardless of the `crs` passed in to interpret
    the bbox; src.exposure.add_elevation_shares reprojects tracts to match.
    """
    from pathlib import Path

    dem_path = Path(dem_path)
    if dem_path.exists():
        return

    import py3dep

    dem = py3dep.get_dem(bbox, resolution=resolution, crs=config.WEB_CRS)
    dem.rio.to_raster(dem_path)


def fetch_nfip_claims(top: int = 1000) -> pd.DataFrame:
    """NFIP claims for both counties, aggregated to claim counts and paid totals per tract."""
    rows = []
    for fips in config.COUNTIES.values():
        county_code = config.STATE_FIPS + fips
        skip = 0
        while True:
            params = {
                "$filter": f"countyCode eq '{county_code}'",
                "$select": "censusGeoid,amountPaidOnBuildingClaim,amountPaidOnContentsClaim,yearOfLoss",
                "$top": top,
                "$skip": skip,
                "$format": "json",
            }
            # the API 503s when spaces are encoded as "+" (requests' default); force %20
            url = f"{config.OPENFEMA_CLAIMS_URL}?{urlencode(params, quote_via=quote)}"
            r = None
            for attempt in range(3):
                try:
                    r = requests.get(url, timeout=120)
                    r.raise_for_status()
                    break
                except requests.exceptions.RequestException:
                    r = None
                    time.sleep(0.5 * 2**attempt)
            if r is None:
                raise RuntimeError(f"NFIP claims query for county {county_code} at skip {skip} keeps failing")
            batch = r.json().get("NfipClaims", [])
            if not batch:
                break
            rows.extend(batch)
            skip += len(batch)
            if len(batch) < top:
                break
    df = pd.DataFrame(rows)
    if df.empty:
        return pd.DataFrame(columns=["GEOID", "claims", "paid_total"])
    df["paid"] = (
        pd.to_numeric(df["amountPaidOnBuildingClaim"], errors="coerce").fillna(0)
        + pd.to_numeric(df["amountPaidOnContentsClaim"], errors="coerce").fillna(0)
    )
    df = df.dropna(subset=["censusGeoid"])
    # censusGeoid is a 12-digit block-group id (tract GEOID + 1-digit block group); truncate to the tract
    df["GEOID"] = df["censusGeoid"].astype(str).str.zfill(12).str[:11]
    return df.groupby("GEOID").agg(claims=("paid", "size"), paid_total=("paid", "sum")).reset_index()
