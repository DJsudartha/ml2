"""Frozen constants shared by the contextual serving runtime and exporter."""

SOURCE_SHA256 = "2db7d7456e1c66794e6c9fc2ab1c27bdbdb46d1ce0df3b89409f9ec0834b9657"
ALLOWED_GAMES = tuple(sorted(
    "MPL_Indonesia_Season_18_Regular_Season_games.json::" + suffix
    for suffix in (
        "series33::game1::1", "series34::game1::2", "series1::game1::1",
        "series5::game1::1", "series15::game1::1", "series21::game1::1",
        "series47::game1::1", "series54::game1::1", "series3::game1::1",
        "series20::game1::1", "series28::game1::1", "series56::game1::2",
        "series65::game1::2", "series7::game1::1", "series23::game1::2",
        "series31::game1::2", "series45::game1::1",
    )
))
BATCHES = ("B1", "R1,R2", "B2,B3", "R3", "R4", "B4,B5", "R5")
