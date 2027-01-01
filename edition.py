"""Fixed patron-only local runner profile; no staff permissions or tools."""
EDITION="patron"
TOOLS=frozenset(("search_catalog","record_details","branch_availability","books_in_series","cover_thumbnail","search_cover_description","search_cover_image","my_account"))
MODE_VAR="PATRON_MODE"
LIVE_MODE="public"
ENV_VARS=("PATRON_KOHA_ORIGIN","PATRON_PUBLIC_CATALOG","PATRON_VISUAL_INDEX","PATRON_MODEL_WEIGHTS","PATRON_SERIES_MANIFEST","PATRON_WIKIDATA","PATRON_METADATA_USER_AGENT")
