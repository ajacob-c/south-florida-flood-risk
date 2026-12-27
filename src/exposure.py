"""Tract-level flood exposure from the FEMA NFHL overlay (pure GeoPandas, no I/O)."""
from __future__ import annotations

import geopandas as gpd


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
