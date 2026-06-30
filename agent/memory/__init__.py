from __future__ import annotations

"""Memory package V2 — Five-layer Hierarchical Memory Manager (HMM).

L1: DocMemory — document-level cache with summaries
L2: ChunkMemory — chunk-level cache with semantic dedup
L3: FactMemoryV2 — hybrid regex+table+Qwen fact extraction
L4: WorkingMemory — per-question reasoning scratchpad
L5: SessionConsolidation — cross-question knowledge accumulation
"""

from agent.memory.doc_memory import DocMemory
from agent.memory.chunk_memory import ChunkMemory
from agent.memory.fact_memory import FactMemoryV2, extract_facts
from agent.memory.compression import MemoryCompressor, compress_evidence
from agent.memory.conflict_ledger import ConflictLedger, check_conflicts
from agent.memory.working_memory import WorkingMemory
from agent.memory.consolidation import SessionConsolidation, get_session_consolidation
from agent.memory.summarizer import summarize_chunk, consolidate_chunk_summaries
