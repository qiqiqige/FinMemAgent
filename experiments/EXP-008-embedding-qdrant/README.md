# EXP-008 embedding and Qdrant lifecycle

This smoke validates the versioned embedding and index lifecycle contracts from `docs/embedding_qdrant_lifecycle_design.md`.

The fixture uses deterministic embeddings and does not claim retrieval accuracy, production throughput, GPU deployment, or remote Qdrant availability. It records provider dimensions, fingerprint stability, collection schema availability, and the lifecycle module surface.

Run with `conda run -n pytorch python experiments/EXP-008-embedding-qdrant/run.py` after activating the project environment. The report is written to `results/smoke-report.json`.
