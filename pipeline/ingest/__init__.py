"""One module per source id in sources.yaml.

Each module has SOURCE_ID, fetch(ctx) -> Path (downloads into data/raw/<source-id>/<date>/) and
parse(raw, **inputs) -> list[dict], a pure function without network. meta(raw) may add envelope facts.
"""
