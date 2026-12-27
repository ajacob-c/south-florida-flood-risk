import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
import rasterio
from rasterio.transform import from_origin
from shapely.geometry import box

import src.exposure  as exposure

CRS = "EPSG:2236"


def _write_dem(path, array, transform, crs=CRS, nodata=-9999.0):
    with rasterio.open(
        path, "w", driver="GTiff", height=array.shape[0], width=array.shape[1],
        count=1, dtype="float32", crs=crs, transform=transform, nodata=nodata,
    ) as dst:
        dst.write(array.astype("float32"), 1)


def test_clean_sfha_filters_dissolves_and_drops_non_polygons():
    nfhl = gpd.GeoDataFrame(
        {
            "SFHA_TF": ["T", "T", "F"],
            "geometry": [box(0, 0, 10, 10), box(5, 5, 15, 15), box(100, 100, 110, 110)],
        },
        crs=CRS,
    )
    sfha = exposure.clean_sfha(nfhl, CRS)
    assert sfha.crs == CRS
    assert sfha.geom_type.isin(["Polygon", "MultiPolygon"]).all()
    assert len(sfha) == 1  # the two "T" boxes overlap and dissolve into one piece; "F" is dropped
    assert sfha.area.iloc[0] == 175  # union of the overlapping boxes, not their sum (100 + 100)


def test_add_sfha_share_computes_area_fractions():
    tracts = gpd.GeoDataFrame(
        {"GEOID": ["A", "B"], "geometry": [box(0, 0, 10, 10), box(20, 20, 30, 30)]},
        crs=CRS,
    )
    sfha = gpd.GeoDataFrame({"geometry": [box(0, 0, 10, 5)]}, crs=CRS)  # covers half of tract A, none of B

    out = exposure.add_sfha_share(tracts, sfha).set_index("GEOID")
    assert out.loc["A", "tract_area"] == 100
    assert out.loc["A", "sfha_area"] == 50
    assert out.loc["A", "sfha_share"] == 0.5
    assert pd.isna(out.loc["B", "sfha_area"])  # no overlapping row to merge -> stays NaN
    assert out.loc["B", "sfha_share"] == 0.0  # but the share calculation treats that as 0


def test_add_sfha_share_sums_multiple_overlapping_pieces():
    tracts = gpd.GeoDataFrame({"GEOID": ["A"], "geometry": [box(0, 0, 10, 10)]}, crs=CRS)
    # two separate flood-zone pieces, each covering a different quarter of the tract
    sfha = gpd.GeoDataFrame(
        {"geometry": [box(0, 0, 5, 5), box(5, 5, 10, 10)]},
        crs=CRS,
    )

    out = exposure.add_sfha_share(tracts, sfha)
    assert out["sfha_area"].iloc[0] == 50  # 25 + 25 summed across both pieces
    assert out["sfha_share"].iloc[0] == 0.5


def test_add_sfha_share_clips_to_one():
    tracts = gpd.GeoDataFrame({"GEOID": ["A"], "geometry": [box(0, 0, 10, 10)]}, crs=CRS)
    # a flood-zone polygon that fully covers (and slightly exceeds) the tract
    sfha = gpd.GeoDataFrame({"geometry": [box(-1, -1, 11, 11)]}, crs=CRS)

    out = exposure.add_sfha_share(tracts, sfha)
    assert out["sfha_share"].iloc[0] == 1.0


def test_add_elevation_shares_computes_below_threshold_fractions(tmp_path):
    # 4x4 grid of 1x1 ft cells; elevation (m) rises by column: 0.0, 0.5, 0.7, 1.0
    # 0,4 is the top-left corner, xsize, ysize
    transform = from_origin(0, 4, 1, 1)
    elev = np.tile([0.0, 0.5, 0.7, 1.0], (4, 1))
    #elev is a 4 row grid where each column has the same elevation
    #[[0.0, 0.5, 0.7, 1.0],
    #[0.0, 0.5, 0.7, 1.0],
    #[0.0, 0.5, 0.7, 1.0],
    #[0.0, 0.5, 0.7, 1.0]]
    dem_path = tmp_path / "dem.tif"
    _write_dem(dem_path, elev, transform)

    tract = gpd.GeoDataFrame({"GEOID": ["A"], "geometry": [box(0, 0, 4, 4)]}, crs=CRS)
    out = exposure.add_elevation_shares(tract, dem_path, thresholds_ft=[1, 2, 3]).set_index("GEOID")

    assert out.loc["A", "below_1ft"] == 0.25   # thr=0.3048m: only the 0.0 column qualifies
    assert out.loc["A", "below_2ft"] == 0.5    # thr=0.6096m: 0.0 and 0.5 qualify
    assert out.loc["A", "below_3ft"] == 0.75   # thr=0.9144m: 0.0, 0.5, 0.7 qualify
    assert out.loc["A", "elev_mean_m"] == pytest.approx(0.55)


def test_add_elevation_shares_reprojects_tracts_to_dem_crs(tmp_path):
    transform = from_origin(0, 4, 1, 1)
    elev = np.tile([0.0, 0.5, 0.7, 1.0], (4, 1))
    dem_path = tmp_path / "dem.tif"
    _write_dem(dem_path, elev, transform)

    tract = gpd.GeoDataFrame({"GEOID": ["A"], "geometry": [box(0, 0, 4, 4)]}, crs=CRS)
    baseline = exposure.add_elevation_shares(tract, dem_path, thresholds_ft=[2])

    tract_other_crs = tract.to_crs("EPSG:4326")  # DEM stays in CRS, only the tract's differs
    reprojected = exposure.add_elevation_shares(tract_other_crs, dem_path, thresholds_ft=[2])

    assert reprojected["below_2ft"].iloc[0] == pytest.approx(baseline["below_2ft"].iloc[0])
