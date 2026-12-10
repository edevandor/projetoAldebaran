# Learning Progress

## XLS ingest and warehouse model

- Introduced: The current source contract accepts `.xls` files (not `.xlsx`) with a fixed report layout; the demo generates synthetic inputs.
- Introduced: The ingest flow preserves a SHA-256-verified original, classifies every worksheet row, carries article/responsible context to detail rows, writes an all-row staging Parquet, and creates a detail-only normalized Parquet.
- Introduced: DuckDB conforms typed Parquet; Python converts exact decimals to text plus scaled integers, then SQLite publishes candidate facts transactionally.
- Introduced: Control tables record files, partitions, load attempts, releases, active release pointers, errors, and reconciliations; `fato_item_documento` stores one source detail row per item with lineage.
- Introduced: Active views expose the selected release. Subtotal differences are warnings; unknown or invalid rows block publication. Current coverage is deliberately not certified.
- Demonstrated understanding: None recorded yet.
- Needs reinforcement: Walk line by line through `discovery.py`, `parser.py`, normalization, and SQLite schema; compare the XLS fact grain and primary key with the control tables.
