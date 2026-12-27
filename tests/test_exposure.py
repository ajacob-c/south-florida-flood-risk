import geopandas as gpd
import pandas as pd
from shapely.geometry import box

from src.exposure import add_sfha_share, clean_sfha

CRS = "EPSG:2236"


def test_clean_sfha_filters_dissolves_and_drops_non_polygons():
    nfhl = gpd.GeoDataFrame(
        {
            "SFHA_TF": ["T", "T", "F"],
            "geometry": [box(0, 0, 10, 10), box(5, 5, 15, 15), box(100, 100, 110, 110)],
        },
        crs=CRS,
    )
    sfha = clean_sfha(nfhl, CRS)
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

    out = add_sfha_share(tracts, sfha).set_index("GEOID")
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

    out = add_sfha_share(tracts, sfha)
    assert out["sfha_area"].iloc[0] == 50  # 25 + 25 summed across both pieces
    assert out["sfha_share"].iloc[0] == 0.5


def test_add_sfha_share_clips_to_one():
    tracts = gpd.GeoDataFrame({"GEOID": ["A"], "geometry": [box(0, 0, 10, 10)]}, crs=CRS)
    # a flood-zone polygon that fully covers (and slightly exceeds) the tract
    sfha = gpd.GeoDataFrame({"geometry": [box(-1, -1, 11, 11)]}, crs=CRS)

    out = add_sfha_share(tracts, sfha)
    assert out["sfha_share"].iloc[0] == 1.0
