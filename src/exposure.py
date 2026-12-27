"""Tract-level flood exposure from the FEMA NFHL overlay and DEM elevation screen
(pure GeoPandas/rasterio over already-downloaded data; no network I/O)."""
from __future__ import annotations

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
from rasterstats import zonal_stats


def clean_sfha(nfhl: gpd.GeoDataFrame, crs: str) -> gpd.GeoDataFrame:
    """Special Flood Hazard Area polygons: valid, dissolved, reprojected to `crs`."""
    sfha = nfhl[nfhl["SFHA_TF"] == "T"].to_crs(crs)
    #repair polygons that have self-intersections or other topology problems
    sfha["geometry"] = sfha.make_valid()
    #dissolve - merges all rows into a single geometry to remove any overlap
    #explode - seperates into separate geometries areas that aren't adjacent
    sfha = sfha.dissolve().explode(index_parts=False)[["geometry"]]
    #remove any non polygon geometries created from make_valid
    return sfha[sfha.geom_type.isin(["Polygon", "MultiPolygon"])]  # make_valid can leave point/line slivers


def add_sfha_share(tracts: gpd.GeoDataFrame, sfha: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Add `tract_area`, `sfha_area`, and `sfha_share` (0-1) columns to `tracts`.

    `tracts` and `sfha` must already share a projected, equal-area-ish CRS.
    """
    #computes intersection between every tract and flood zone polygon
    inter = gpd.overlay(tracts, sfha, how="intersection", keep_geom_type=True)
    #computes area of intersection
    inter["a"] = inter.area

    out = tracts.copy()
    #computes the whole area of each tract
    out["tract_area"] = out.area
    #there could be multiple flood areas in the same tract. sum those up.
    geo_flood_area = inter.groupby("GEOID")["a"].sum().rename("sfha_area")
    #merges flood area to out 
    out = out.merge(geo_flood_area, on="GEOID", how="left")
    sfha_area = out["sfha_area"].fillna(0)
    tract_area = out["tract_area"]
    out["sfha_share"] = (sfha_area / tract_area).clip(0, 1)
    return out


def add_elevation_shares(
    tracts: gpd.GeoDataFrame,
    dem_path,
    thresholds_ft: list[float],
    ft_to_m: float = 0.3048,
) -> gpd.GeoDataFrame:
    """Add a `below_<ft>ft` share column per threshold, plus `elev_mean_m`.

    Each share is the fraction (0-1) of a tract's DEM cells at or below that
    threshold: a bathtub screen, not a hydrologic model.

    `tracts` need not already share the DEM's CRS — it's reprojected internally,
    since e.g. py3dep.get_dem ignores the CRS it's asked for and always returns
    EPSG:5070, and zonal_stats silently yields 0 valid pixels on a CRS mismatch
    instead of raising.
    """
    with rasterio.open(dem_path) as src:
        dem_crs = src.crs
    tracts_dem_crs = tracts.to_crs(dem_crs)

    out = tracts.copy()
    for ft in thresholds_ft:
        thr_m = ft * ft_to_m

        # single-parameter: zonal_stats inspects add_stats' arity and feeds a
        # 2-param function (masked, feature_properties) instead, so thr_m must
        # come from this closure, not a second parameter.
        def share(x):
            if not x.count(): # x.count is valid number of pixels in tract
                return np.nan
            # x.compressed- valid pixels in flat array
            # mean is fraction of pixels below thr_m
            return float((x.compressed() <= thr_m).mean())

        #for all rasters in each tract get fraction of pixels below elevation provided
        stats = zonal_stats(
            tracts_dem_crs, str(dem_path), all_touched=False, stats=[],
            add_stats={"share": share},
        )
        _share = [s["share"] for s in stats]
        out[f"below_{ft}ft"] = pd.Series(_share, index=tracts.index)

    # gets each tract's average elavation
    # mean_stats is a dict looks like [{"mean": 1.23}, {"mean": 4.56}, ...]
    mean_stats = zonal_stats(
        tracts_dem_crs, str(dem_path), stats=["mean"],
    )
    # list of just the mean value
    means = [s["mean"] for s in mean_stats]
    # adds means as a value to out
    out["elev_mean_m"] = pd.Series(means, index=tracts.index)
    return out
