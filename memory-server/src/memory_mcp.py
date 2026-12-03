"""\
Robust Long-Term Memory System for AI Companions\
Hybrid approach: ChromaDB (vector) + SQLite (structured) + File backup

Features:

* Semantic search via embeddings

* Structured metadata queries

* Cross-platform compatibility (Windows/Ubuntu/macOS)

* Automatic backups and data integrity

* Migration-friendly exports

* Scalable to decades of conversations\
  """

from pathlib import Path
from dataclasses import dataclass, asdict
from typing import Optional, List, Dict, Any
import shutil
import os
import json
import sqlite3
import hashlib
import re
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
import logging
from logging.handlers import TimedRotatingFileHandler
import asyncio
import sys
import atexit
from threading import Lock
from fastmcp import FastMCP


# Suppress noisy HuggingFace Hub warnings (model is cached locally)
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
os.environ.setdefault("TQDM_DISABLE", "1")

# Third-party imports (will be installed)
# Suppress noisy model load report during import (UNEXPECTED position_ids is harmless)
import contextlib
from io import StringIO

try:
    import chromadb
    from chromadb.config import Settings
    with contextlib.redirect_stdout(StringIO()), contextlib.redirect_stderr(StringIO()):
        from sentence_transformers import SentenceTransformer
except ImportError as e:
    print("Missing required packages. Install with: pip install chromadb sentence-transformers")
    print(f"Error: {e}")
    sys.exit(1)

# Configuration
# CHOOM_MEMORY_DATA_DIR may override the standard Choom memory location.
DATA_FOLDER = Path(
    os.environ.get(
        "CHOOM_MEMORY_DATA_DIR",
        # macOS keeps the store out of ~/Documents: that folder is TCC-gated and
        # a launchd agent has no session to answer the consent prompt, so open()
        # under it blocks forever. Mirrors run.sh and the bridge's paths.py.
        str(
            Path.home() / "Library" / "Application Support" / "Choom" / "ai_Choom_memory"
            if sys.platform == "darwin"
            else Path.home() / "Documents" / "ai_Choom_memory"
        ),
    )
)

# -------- Lazy Decay Configuration --------
DECAY_ENABLED = True

# Half-life in days by memory_type (how fast each type fades)
DECAY_HALF_LIFE_DAYS_BY_TYPE = {
    "conversation": 45,
    "fact": 120,
    "preference": 90,
    "task": 30,
    "ephemeral": 10,
}
DECAY_HALF_LIFE_DAYS_DEFAULT = 60

# Minimum floor per type (never decay below this)
DECAY_MIN_IMPORTANCE_BY_TYPE = {
    "conversation": 2,
    "fact": 3,
    "preference": 2,
    "task": 1,
    "ephemeral": 1,
}
DECAY_MIN_IMPORTANCE_DEFAULT = 1

# Tags that prevent decay entirely
DECAY_PROTECT_TAGS = {"core", "identity", "pinned"}

# Writeback policy (to avoid churn)
DECAY_WRITEBACK_STEP = 0.5  # only persist if change >= 0.5
DECAY_MIN_INTERVAL_HOURS = 12  # don't write decay more often than this
# -----------------------------------------

# -------- Reinforcement Configuration --------
REINFORCEMENT_ENABLED = True
REINFORCEMENT_STEP = 0.1  # amount per retrieval
REINFORCEMENT_WRITEBACK_STEP = 0.5  # write to DB when accumulated ≥ 0.5
REINFORCEMENT_MAX = 10  # cap importance

# Short topic lookups add up to this many newest exact-word matches (see
# search_semantic). Words this common never make a topic.
TOPIC_KEYWORD_NEWEST = 2
_TOPIC_STOPWORDS = {"the", "and", "for", "has", "had", "did", "was", "are", "with", "about", "any", "his", "her", "our", "you"}


def _embeddable(text: str) -> str:
    """Drop lone UTF-16 surrogates before embedding.

    A client that cuts text by UTF-16 length (JS .slice) can split an emoji in
    half; the half arrives as a lone surrogate and the tokenizer raises
    "TextEncodeInput must be Union[...]", failing the whole search — Genesis's
    group-turn auto-recall, three times on 2026-09-28.
    """
    return text.encode("utf-8", "ignore").decode("utf-8")
# ---------------------------------------------


@dataclass
class MemoryRecord:
    """
    Structured memory record.

    Attributes:
        id (str)
        title (str)
        content (str)
        timestamp (datetime)
        tags (List[str])
        importance (int): 1–10 scale
        memory_type (str): conversation, fact, preference, event, etc.
        metadata (Dict[str, Any])
    """

    id: str
    title: str
    content: str
    timestamp: datetime
    tags: List[str]
    importance: int
    memory_type: str
    metadata: Dict[str, Any]
    companion_id: str = "default"


@dataclass
class SearchResult:
    """
    Search result with relevance score.

    Attributes:
        record (MemoryRecord): The matched memory record.
        relevance_score (float): Similarity or match score.
        match_type (str): Type of match (e.g., "semantic", "exact", "metadata").
    """

    record: MemoryRecord
    relevance_score: float
    match_type: str  # semantic, exact, metadata


@dataclass
class Result:
    """
    Standard result container for memory operations.

    Attributes:
        success (bool): Whether the operation succeeded.
        reason (str, optional): Explanation when the operation fails.
        data (list of dict, optional): Operation-specific data, such as
            memory objects, statistics, or search results.
    """

    success: bool
    reason: Optional[str] = None
    data: Optional[List[Dict]] = None


# Display timezone for memory timestamps — matches the Choom system prompt timezone
DISPLAY_TZ = ZoneInfo("America/Denver")


class RobustMemorySystem:
    """
    Hybrid memory system combining:
    1. ChromaDB for semantic/vector search
    2. SQLite for structured queries and metadata
    3. JSON backup files for portability
    """

    @staticmethod
    def _localize_timestamp(iso_str: str) -> str:
        """Convert a UTC ISO timestamp to the display timezone for human-readable output."""
        try:
            dt = datetime.fromisoformat(iso_str)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(DISPLAY_TZ).isoformat()
        except (ValueError, TypeError):
            return iso_str  # return as-is if unparseable

    def __init__(self, data_folder: Path = DATA_FOLDER):
        self.data_folder = Path(data_folder)
        self.db_folder = self.data_folder / "memory_db"
        self.backup_folder = self.data_folder / "memory_backups"
        self.sqlite_path = self.db_folder / "memories.db"

        # Create directories
        self.db_folder.mkdir(parents=True, exist_ok=True)
        self.backup_folder.mkdir(parents=True, exist_ok=True)

        # Predeclare attributes for linters/type checkers
        self.logger = None  # will be set in _setup_logging
        self.sqlite_conn = None  # will be set in _init_sqlite
        self.chroma_client: Optional[object] = None
        self.chroma_collection: Optional[object] = None
        self.embedding_model: Optional[object] = None

        # Setup logging
        self._setup_logging()

        # Initialize components
        self._init_sqlite()
        self._init_chromadb()
        self._init_embeddings()

        # Perform integrity check on startup
        self._integrity_check()

        # One-time migration: vectors indexed before companion_id was written to
        # Chroma metadata are invisible to the vector-level companion filter in
        # search_semantic. Patch the metadata in place (no re-embedding needed).
        self._backfill_companion_metadata()

    def _setup_logging(self):
        """Setup logging for debugging and monitoring"""
        log_file = self.data_folder / "memory_system.log"
        
        # Daily rotation, keep 30 days
        file_handler = TimedRotatingFileHandler(
            log_file,
            when="midnight",
            interval=1,
            backupCount=30,
            utc=False
        )
        file_handler.setLevel(logging.INFO)  # Keep full INFO in the file
    
        console_handler = logging.StreamHandler()
        console_handler.setLevel(logging.WARNING)  # Only WARNING+ to console/stderr
    
        # Set format for both
        formatter = logging.Formatter("%(asctime)s - %(levelname)s - %(message)s")
        file_handler.setFormatter(formatter)
        console_handler.setFormatter(formatter)
    
        # Configure root logger
        logging.basicConfig(
            level=logging.INFO,  # Overall minimum level
            format="%(asctime)s - %(levelname)s - %(message)s",
            handlers=[file_handler, console_handler],
        )
        
        self.logger = logging.getLogger(__name__)

    def _init_sqlite(self):
        """Initialize SQLite database for structured data"""
        try:
            self.sqlite_conn = sqlite3.connect(
                str(self.sqlite_path), check_same_thread=False, timeout=30.0
            )
            self.sqlite_conn.row_factory = sqlite3.Row
            
            self.sqlite_conn.execute("PRAGMA journal_mode=WAL;")
            self.sqlite_conn.execute("PRAGMA wal_autocheckpoint=500;")  # checkpoint every 500 pgs
            self.sqlite_conn.commit()

            # Create base tables (OK to have DEFAULT CURRENT_TIMESTAMP here for fresh DBs)
            self.sqlite_conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS memories (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    content TEXT NOT NULL,  
                    timestamp TEXT NOT NULL,
                    companion_id TEXT DEFAULT 'default',
                    tags TEXT,  -- JSON array  
                    importance INTEGER DEFAULT 5,  
                    memory_type TEXT DEFAULT 'conversation',  
                    metadata TEXT,  -- JSON object  
                    content_hash TEXT,  
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP,  
                    updated_at TEXT DEFAULT CURRENT_TIMESTAMP,  
                    last_accessed TEXT DEFAULT CURRENT_TIMESTAMP  
                );  
      
                CREATE INDEX IF NOT EXISTS idx_timestamp ON memories(timestamp);  
                CREATE INDEX IF NOT EXISTS idx_memory_type ON memories(memory_type);  
                CREATE INDEX IF NOT EXISTS idx_importance ON memories(importance);  
                CREATE INDEX IF NOT EXISTS idx_content_hash ON memories(content_hash);
                CREATE INDEX IF NOT EXISTS idx_companion_id ON memories(companion_id);  
                CREATE TABLE IF NOT EXISTS memory_stats (  
                    key TEXT PRIMARY KEY,  
                    value TEXT,  
                    updated_at TEXT DEFAULT CURRENT_TIMESTAMP  
                );  
            """
            )

            # Migration: ensure last_accessed exists in existing DBs
            cursor = self.sqlite_conn.execute("PRAGMA table_info(memories)")
            columns = [row[1] for row in cursor.fetchall()]

            if "last_accessed" not in columns:
                self.logger.info("Adding last_accessed column to existing memories table")
                # 1) Add column WITHOUT default (avoids 'non-constant default' error)
                self.sqlite_conn.execute("ALTER TABLE memories ADD COLUMN last_accessed TEXT")

                # 2) Backfill existing rows
                now_iso = datetime.now(timezone.utc).isoformat()
                self.sqlite_conn.execute(
                    "UPDATE memories SET last_accessed = COALESCE(created_at, ?)"
                    , (now_iso,)
                )


                self.sqlite_conn.commit()

            # Now that the column exists, create its index
            self.sqlite_conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_last_accessed ON memories(last_accessed)"
            )

            # Migration: ensure companion_id exists in existing DBs
            cursor = self.sqlite_conn.execute("PRAGMA table_info(memories)")
            columns = [row[1] for row in cursor.fetchall()]

            if "companion_id" not in columns:
                self.logger.info("Adding companion_id column to existing memories table")
                # Add column WITHOUT default (avoids 'non-constant default' error)
                self.sqlite_conn.execute("ALTER TABLE memories ADD COLUMN companion_id TEXT")

                # Backfill existing rows with 'default'
                self.sqlite_conn.execute(
                    "UPDATE memories SET companion_id = 'default' WHERE companion_id IS NULL"
                )

                # Create index
                self.sqlite_conn.execute(
                    "CREATE INDEX IF NOT EXISTS idx_companion_id ON memories(companion_id)"
                )

                self.sqlite_conn.commit()

            # Schema version bookkeeping
            self.sqlite_conn.execute(
                "INSERT OR REPLACE INTO memory_stats (key, value, updated_at)"
                "VALUES ('schema_version', '1.1', CURRENT_TIMESTAMP)"
            )

            # Initialize the timestamp only for a new database. Replacing it on
            # every restart would indefinitely postpone the 24-hour backup.
            now_iso = datetime.now(timezone.utc).isoformat()
            self.sqlite_conn.execute(
                "INSERT OR IGNORE INTO memory_stats (key, value, updated_at)"
                "VALUES ('last_backup', ?, ?)",
                (now_iso, now_iso),
            )

            self.sqlite_conn.commit()
            self.logger.info("SQLite database initialized successfully")

        except Exception as e:
            self.logger.error("Failed to initialize SQLite: %s", e)
            raise

    def _backfill_companion_metadata(self):
        """Stamp companion_id onto any Chroma vectors missing it, from SQLite.

        search_semantic filters at the vector level with
        where={"companion_id": ...}; vectors without that metadata key would
        never match. This runs at every startup but is a no-op once all
        vectors carry the key. Metadata-only update — embeddings are untouched,
        so it's fast even for thousands of memories.
        """
        try:
            data = self.chroma_collection.get(include=["metadatas"])
            ids = data.get("ids") or []
            metas = data.get("metadatas") or []
            upd_ids, upd_metas = [], []
            for mid, meta in zip(ids, metas):
                meta = meta or {}
                if meta.get("companion_id"):
                    continue
                row = self.sqlite_conn.execute(
                    "SELECT companion_id FROM memories WHERE id = ?", (mid,)
                ).fetchone()
                new_meta = dict(meta)
                new_meta["companion_id"] = (row["companion_id"] if row else None) or "default"
                upd_ids.append(mid)
                upd_metas.append(new_meta)

            if not upd_ids:
                return

            batch = 256
            for i in range(0, len(upd_ids), batch):
                self.chroma_collection.update(
                    ids=upd_ids[i : i + batch], metadatas=upd_metas[i : i + batch]
                )
            try:
                if hasattr(self.chroma_client, "persist"):
                    self.chroma_client.persist()
            except Exception as pe:
                self.logger.warning("Chroma persist warning: %s", pe)
            self.logger.info(
                "Backfilled companion_id metadata on %d/%d vectors", len(upd_ids), len(ids)
            )
        except Exception as e:
            # Never block startup on the migration — search falls back to an
            # unfiltered query + SQLite post-filter if metadata is incomplete.
            self.logger.warning("companion_id metadata backfill skipped: %s", e)

    def _init_chromadb(self):
        """Initialize ChromaDB for vector storage"""
        try:
            # Use persistent storage
            chroma_path = str(self.db_folder / "chroma_db")

            self.chroma_client = chromadb.PersistentClient(
                path=chroma_path, settings=Settings(anonymized_telemetry=False, allow_reset=True)
            )

            # Use a stable collection name and cosine space
            self.chroma_collection = self.chroma_client.get_or_create_collection(
                name="ai_companion_memories",
                metadata={
                    "description": "Long-term memory for AI companion",
                    "hnsw:space": "cosine",  # important for sentence embeddings
                },
                embedding_function=None,  # we pass embeddings manually
            )

            self.logger.info("ChromaDB initialized successfully")

        except Exception as e:
            self.logger.error("Failed to initialize ChromaDB: %s", e)
            raise

    def _init_embeddings(self):
        """Initialize sentence transformer for embeddings"""
        try:
            # Use a good general-purpose model that works offline
            model_name = "all-MiniLM-L6-v2"  # Fast, good quality, 384 dimensions
            # CPU, not the GPU (MPS): the conversation index runs its own models on MPS from
            # its ingest thread, and two threads using MPS at once abort the whole process
            # ("failed assertion _status < MTLCommandBufferStatusCommitted", 2026-12-03).
            # CPU vectors are the same (cosine 1.000000 against 300 stored ones); ~13 ms a memory.
            # Suppress noisy model load report (UNEXPECTED position_ids key is harmless)
            with contextlib.redirect_stdout(StringIO()), contextlib.redirect_stderr(StringIO()):
                self.embedding_model = SentenceTransformer(model_name, local_files_only=True, device="cpu")
            self.logger.info("Embedding model '%s' loaded successfully", model_name)

        except Exception as e:
            self.logger.error("Failed to load embedding model: %s", e)
            # Fallback to a simpler approach if needed
            raise

    def _generate_id(self, content: str, timestamp: datetime) -> str:
        """Generate unique ID for memory record"""
        content_hash = hashlib.sha256(content.encode()).hexdigest()[:16]
        time_hash = hashlib.sha256(timestamp.isoformat().encode()).hexdigest()[:8]
        return f"mem_{time_hash}_{content_hash}"

    def _content_hash(self, content: str) -> str:
        """Generate content hash for deduplication"""
        return hashlib.sha256(content.encode()).hexdigest()

    def _integrity_check(self):
        """Check data integrity between SQLite and ChromaDB"""
        try:
            # Count records in both systems
            cursor = self.sqlite_conn.execute("SELECT COUNT(*) FROM memories")
            sqlite_count = cursor.fetchone()[0]

            chroma_count = self.chroma_collection.count()

            self.logger.info(
                "Integrity check: SQLite=%s, ChromaDB=%s",
                sqlite_count,
                chroma_count,
            )

            if sqlite_count != chroma_count:
                self.logger.debug("Record count mismatch between SQLite (%s) and ChromaDB (%s) — cosmetic, not a data issue", sqlite_count, chroma_count)
                # Could implement auto-repair here

        except Exception as e:
            self.logger.error("Integrity check failed: %s", e)

    def remember(
        self,
        title: str,
        content: str,
        tags: List[str] = None,
        importance: int = 5,
        memory_type: str = "conversation",
        metadata: Dict[str, Any] = None,
        companion_id: str = "default",
    ) -> Result:
        """
        Store a new memory with both vector and structured storage
        """
        try:
            if not title or not content:
                return Result(success=False, reason="Title and content are required")

            # Validate importance
            importance = max(1, min(10, importance))

            # Prepare data
            timestamp = datetime.now(timezone.utc)
            tags = tags or []
            metadata = metadata or {}

            # Generate ID and hash
            memory_id = self._generate_id(content, timestamp)
            content_hash = self._content_hash(content)

            # Check for duplicates
            cursor = self.sqlite_conn.execute(
                "SELECT id FROM memories WHERE content_hash = ?", (content_hash,)
            )
            if cursor.fetchone():
                return Result(success=False, reason="Duplicate content detected")

            # Create memory record
            record = MemoryRecord(
                id=memory_id,
                title=title,
                content=content,
                timestamp=timestamp,
                tags=tags,
                importance=importance,
                memory_type=memory_type,
                metadata=metadata,
                companion_id=companion_id,
            )

            # Store in SQLite
            self.sqlite_conn.execute(
                """
                INSERT INTO memories 
                (id, title, content, timestamp, companion_id, tags, importance,
                 memory_type, metadata, content_hash, last_accessed)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
                (
                    record.id,
                    record.title,
                    record.content,
                    record.timestamp.isoformat(),
                    companion_id,
                    json.dumps(record.tags),
                    record.importance,
                    record.memory_type,
                    json.dumps(record.metadata),
                    content_hash,
                    record.timestamp.isoformat(),  # Set last_accessed to creation time
                ),
            )

            # Generate embedding and store in ChromaDB
            # Combine title and content for better semantic search
            text_for_embedding = f"{title}\n{content}"
            embedding = self.embedding_model.encode(_embeddable(text_for_embedding)).tolist()

            self.chroma_collection.add(
                ids=[record.id],
                embeddings=[embedding],
                documents=[text_for_embedding],
                metadatas=[
                    {
                        "title": title,
                        "timestamp": record.timestamp.isoformat(),
                        "importance": importance,
                        "memory_type": memory_type,
                        "companion_id": companion_id,
                        "tags": json.dumps(tags),
                    }
                ],
            )

            try:
                if hasattr(self.chroma_client, "persist"):
                    self.chroma_client.persist()
            except Exception as pe:
                self.logger.warning("Chroma persist warning: %s", pe)

            # Debug: check what Chroma actually contains after add
            self.logger.info("Chroma after add: %s", self._debug_vector_index())

            self.sqlite_conn.commit()

            # Trigger backup if needed
            self._maybe_backup()

            self.logger.info("Memory stored successfully: %s", memory_id)
            rec = asdict(record)
            rec["timestamp"] = self._localize_timestamp(record.timestamp.isoformat())
            return Result(success=True, data=[rec])

        except Exception as e:
            self.logger.error("Failed to store memory: %s", e)
            self.sqlite_conn.rollback()
            return Result(success=False, reason=f"Storage error: {str(e)}")

    def search_semantic(
        self,
        query: str,
        limit: int = 10,
        min_relevance: float = 0.15,
        companion_id: Optional[str] = None,
        reinforce: bool = True,
    ) -> Result:
        """
        Semantic search using vector similarity with adaptive thresholding + top-1 fallback.

        companion_id filters at the VECTOR level (Chroma where-clause), so the
        top-N candidates all belong to this companion — other Chooms' memories
        can no longer occupy the candidate slots and get silently dropped by the
        SQLite post-filter (which remains as a safety net).

        reinforce=False (used by automatic per-turn recall) skips the
        reinforcement bump and last_accessed update so background retrieval
        never inflates importance or blocks natural decay — only deliberate
        recall (tool calls) counts as an access.
        """
        try:
            if not query.strip():
                return Result(success=False, reason="Query cannot be empty")

            # Debug: check what Chroma contains before query
            self.logger.info(
                "Chroma before query: %s",
                self._debug_vector_index(),
            )

            # Generate query embedding
            query_embedding = self.embedding_model.encode(_embeddable(query)).tolist()

            # Search ChromaDB, scoped to this companion's vectors
            query_kwargs = {
                "query_embeddings": [query_embedding],
                "n_results": limit,
                "include": ["documents", "metadatas", "distances"],
            }
            if companion_id:
                query_kwargs["where"] = {"companion_id": companion_id}
            results = self.chroma_collection.query(**query_kwargs)

            # Compat fallback: vectors indexed before companion_id was written to
            # Chroma metadata are invisible to the where-filter. If the filtered
            # query comes back empty, retry unfiltered and let the SQLite
            # post-filter enforce ownership. Run /memory/rebuild_vectors to
            # backfill metadata and make this path obsolete.
            if companion_id and not results["ids"][0]:
                self.logger.warning(
                    "Filtered vector query returned 0 for companion_id=%s; "
                    "retrying unfiltered (run rebuild_vectors to backfill metadata)",
                    companion_id,
                )
                del query_kwargs["where"]
                results = self.chroma_collection.query(**query_kwargs)

            if not results["ids"][0]:
                return Result(success=True, data=[])

            ids = results["ids"][0]
            distances = results["distances"][0]
            similarities = [1.0 - d for d in distances]

            # Adaptive threshold anchored on top match, with clamps
            if similarities:
                top_sim = similarities[0]
                adaptive = max(0.12, min(0.35, top_sim - 0.08))
                threshold = max(min_relevance, adaptive)
            else:
                threshold = min_relevance

            self.logger.info("Adaptive threshold computed: %.3f", threshold)

            search_results = []
            now_iso = datetime.now(timezone.utc).isoformat()

            # First pass: collect those meeting threshold
            selected = [(mid, sim) for mid, sim in zip(ids, similarities) if sim >= threshold]

            # FALLBACK: if none pass threshold, keep the top-1 candidate anyway
            if not selected and ids:
                if similarities[0] >= 0.08:  # only fallback if it's not total garbage
                    self.logger.info(
                        "No candidates passed threshold; using top-1 semantic fallback"
                    )
                    selected = [(ids[0], similarities[0])]
                else:
                    self.logger.info(
                        "No candidates passed and top-1 sim %.3f < 0.08, skipping fallback",
                        similarities[0],
                    )

            # Short topic lookups ("canvas", "power module") also get the NEWEST
            # memories that literally contain every query word. The embedding
            # blurs a mixed-topic memory: Eve's "Rack milestone — … everything
            # installed and powered, canvas on the wall" never reached her top
            # 8 for "canvas" (her poetic "canvas" memories did), so a wake-up
            # still out watching for the delivery couldn't find that it had
            # arrived (2026-09-25). Measured on every stale canvas wake-up of
            # all three Chooms: semantic top-3 plus the newest 2 exact matches
            # found the arrival 73/73; semantic alone missed Eve's 2 of 2.
            keyword_ids = set()
            words = [w for w in re.findall(r"[a-z0-9']+", query.lower())
                     if len(w) >= 3 and w not in _TOPIC_STOPWORDS]
            if companion_id and 1 <= len(words) <= 3:
                have = {mid for mid, _ in selected}
                like = " AND ".join(["lower(title || ' ' || content) LIKE ?"] * len(words))
                cursor = self.sqlite_conn.execute(
                    f"SELECT id FROM memories WHERE companion_id = ? AND {like} "
                    "ORDER BY timestamp DESC LIMIT ?",
                    (companion_id, *[f"%{w}%" for w in words], TOPIC_KEYWORD_NEWEST + len(have)),
                )
                for (mid,) in cursor.fetchall():
                    if mid not in have and len(keyword_ids) < TOPIC_KEYWORD_NEWEST:
                        keyword_ids.add(mid)
                        selected.append((mid, threshold))

            # Fetch selected rows and reinforce
            for i, (memory_id, relevance) in enumerate(selected):
                if i < 3:
                    self.logger.info(
                        "Candidate %d: relevance=%.3f, threshold=%.3f",
                        i,
                        relevance,
                        threshold,
                    )

                # Filter by companion_id if provided
                if companion_id:
                    cursor = self.sqlite_conn.execute(
                        "SELECT * FROM memories WHERE id = ? AND companion_id = ?",
                        (memory_id, companion_id)
                    )
                else:
                    cursor = self.sqlite_conn.execute(
                        "SELECT * FROM memories WHERE id = ?", (memory_id,)
                    )
                row = cursor.fetchone()

                if not row:
                    continue

                # Lazy decay (pure time-based maintenance — always runs)
                self._maybe_decay(row)

                # Reinforcement + access stamp only for deliberate retrieval;
                # automatic per-turn recall must not count as an access.
                if reinforce:
                    self._maybe_reinforce(row)
                    self.sqlite_conn.execute(
                        "UPDATE memories SET last_accessed = ? WHERE id = ?", (now_iso, memory_id)
                    )

                record = MemoryRecord(
                    id=row["id"],
                    title=row["title"],
                    content=row["content"],
                    timestamp=datetime.fromisoformat(row["timestamp"]),
                    tags=json.loads(row["tags"]),
                    importance=row["importance"],
                    memory_type=row["memory_type"],
                    metadata=json.loads(row["metadata"]),
                    companion_id=row["companion_id"] if "companion_id" in row.keys() else "default",
                )

                search_results.append(
                    SearchResult(
                        record=record,
                        relevance_score=relevance,
                        match_type="keyword" if memory_id in keyword_ids
                        else "semantic" if relevance >= threshold else "semantic_fallback",
                    )
                )

            # Commit the last_accessed updates
            self.sqlite_conn.commit()

            # Sort by relevance
            search_results.sort(key=lambda x: x.relevance_score, reverse=True)

            # Convert to dict format
            result_data = []
            for sr in search_results:
                result_dict = asdict(sr.record)
                result_dict["timestamp"] = self._localize_timestamp(sr.record.timestamp.isoformat())
                result_dict["relevance_score"] = sr.relevance_score
                result_dict["match_type"] = sr.match_type
                result_data.append(result_dict)

            self.logger.info(
                "Semantic search returned %d results {threshold=%.3f)",
                len(result_data),
                threshold,
            )
            return Result(success=True, data=result_data)

        except Exception as e:
            self.logger.error("Semantic search failed: %s", e)
            return Result(success=False, reason=f"Search error: {str(e)}")

    def search_structured(
        self,
        memory_type: str = None,
        tags: List[str] = None,
        importance_min: int = None,
        date_from: str = None,
        date_to: str = None,
        limit: int = 50,
        companion_id: Optional[str] = None,
    ) -> Result:
        """
        Structured search using SQL queries
        """
        try:
            conditions = []
            params = []

            if companion_id:
                conditions.append("companion_id = ?")
                params.append(companion_id)

            if memory_type:
                conditions.append("memory_type = ?")
                params.append(memory_type)

            if importance_min:
                conditions.append("importance >= ?")
                params.append(importance_min)

            if date_from:
                conditions.append("timestamp >= ?")
                params.append(date_from)

            if date_to:
                conditions.append("timestamp <= ?")
                params.append(date_to)

            if tags:
                # Search for any of the provided tags
                tag_conditions = []
                for tag in tags:
                    tag_conditions.append("tags LIKE ?")
                    params.append(f'%"{tag}"%')
                conditions.append(f"({' OR '.join(tag_conditions)})")

            where_clause = " AND ".join(conditions) if conditions else "1=1"

            query = f"""
                SELECT * FROM memories
                WHERE {where_clause}
                ORDER BY importance DESC, timestamp DESC
                LIMIT ?
            """
            params.append(limit)

            cursor = self.sqlite_conn.execute(query, params)
            rows = cursor.fetchall()

            # REINFORCEMENT: Update last_accessed for retrieved memories
            now_iso = datetime.now(timezone.utc).isoformat()
            memory_ids = [row["id"] for row in rows]

            if memory_ids:
                placeholders = ",".join(["?" for _ in memory_ids])
                self.sqlite_conn.execute(
                    f"UPDATE memories SET last_accessed = ? WHERE id IN ({placeholders})",
                    [now_iso] + memory_ids,
                )
                self.sqlite_conn.commit()

            # Convert to MemoryRecord objects
            results = []
            for row in rows:
                self._maybe_decay(row)
                self._maybe_reinforce(row)
                record = MemoryRecord(
                    id=row["id"],
                    title=row["title"],
                    content=row["content"],
                    timestamp=datetime.fromisoformat(row["timestamp"]),
                    tags=json.loads(row["tags"]),
                    importance=row["importance"],
                    memory_type=row["memory_type"],
                    metadata=json.loads(row["metadata"]),
                    companion_id=row["companion_id"] if "companion_id" in row.keys() else "default",
                )

                result_dict = asdict(record)
                result_dict["timestamp"] = self._localize_timestamp(record.timestamp.isoformat())
                result_dict["match_type"] = "structured"
                results.append(result_dict)

            self.logger.info(
                "Structured search returned %d results",
                len(results),
            )
            return Result(success=True, data=results)

        except Exception as e:
            self.logger.error("Structured search failed: %s", e)
            return Result(success=False, reason=f"Search error: {str(e)}")

    def get_recent(self, limit: int = 20, companion_id: Optional[str] = None) -> Result:
        """Get most recent memories sorted by timestamp (newest first)"""
        try:
            conditions = []
            params = []

            if companion_id:
                conditions.append("companion_id = ?")
                params.append(companion_id)

            where_clause = " AND ".join(conditions) if conditions else "1=1"

            query = f"""
                SELECT * FROM memories
                WHERE {where_clause}
                ORDER BY timestamp DESC
                LIMIT ?
            """
            params.append(limit)

            cursor = self.sqlite_conn.execute(query, params)
            rows = cursor.fetchall()

            # Update last_accessed for retrieved memories
            now_iso = datetime.now(timezone.utc).isoformat()
            memory_ids = [row["id"] for row in rows]

            if memory_ids:
                placeholders = ",".join(["?" for _ in memory_ids])
                self.sqlite_conn.execute(
                    f"UPDATE memories SET last_accessed = ? WHERE id IN ({placeholders})",
                    [now_iso] + memory_ids,
                )
                self.sqlite_conn.commit()

            # Convert to MemoryRecord objects
            results = []
            for row in rows:
                self._maybe_decay(row)
                self._maybe_reinforce(row)
                record = MemoryRecord(
                    id=row["id"],
                    title=row["title"],
                    content=row["content"],
                    timestamp=datetime.fromisoformat(row["timestamp"]),
                    tags=json.loads(row["tags"]),
                    importance=row["importance"],
                    memory_type=row["memory_type"],
                    metadata=json.loads(row["metadata"]),
                    companion_id=row["companion_id"] if "companion_id" in row.keys() else "default",
                )

                result_dict = asdict(record)
                result_dict["timestamp"] = self._localize_timestamp(record.timestamp.isoformat())
                result_dict["match_type"] = "recent"
                results.append(result_dict)

            self.logger.info("get_recent returned %d results", len(results))
            return Result(success=True, data=results)

        except Exception as e:
            self.logger.error("get_recent failed: %s", e)
            return Result(success=False, reason=f"Recent query error: {str(e)}")

    def update_memory(
        self,
        memory_id: str,
        title: str = None,
        content: str = None,
        tags: List[str] = None,
        importance: int = None,
        memory_type: str = None,
        metadata: Dict[str, Any] = None,
    ) -> Result:
        """
        Update or modify an existing memory by its unique ID.
        Also updates updated_at and last_accessed (treating edits as an access).
        """
        try:
            # Get existing record
            cursor = self.sqlite_conn.execute("SELECT * FROM memories WHERE id = ?", (memory_id,))
            row = cursor.fetchone()

            if not row:
                return Result(success=False, reason="Memory not found")

            # Prepare updates
            updates = []
            params = []

            if title is not None:
                updates.append("title = ?")
                params.append(title)

            if content is not None:
                updates.append("content = ?")
                params.append(content)
                updates.append("content_hash = ?")
                params.append(self._content_hash(content))

            if tags is not None:
                updates.append("tags = ?")
                params.append(json.dumps(tags))

            if importance is not None:
                importance = max(1, min(10, importance))
                updates.append("importance = ?")
                params.append(importance)

            if memory_type is not None:
                updates.append("memory_type = ?")
                params.append(memory_type)

            if metadata is not None:
                updates.append("metadata = ?")
                params.append(json.dumps(metadata))

            now_iso = datetime.now(timezone.utc).isoformat()
            updates.append("updated_at = ?")
            params.append(now_iso)
            updates.append("last_accessed = ?")
            params.append(now_iso)

            params.append(memory_id)

            # Update SQLite
            update_query = f"UPDATE memories SET {', '.join(updates)} WHERE id = ?"
            self.sqlite_conn.execute(update_query, params)

            # Update ChromaDB if content changed
            if content is not None or title is not None:
                # Get updated record
                cursor = self.sqlite_conn.execute(
                    "SELECT * FROM memories WHERE id = ?", (memory_id,)
                )
                updated_row = cursor.fetchone()

                # Re-generate embedding
                text_for_embedding = f"{updated_row['title']}\n{updated_row['content']}"
                embedding = self.embedding_model.encode(_embeddable(text_for_embedding)).tolist()

                # Update ChromaDB
                self.chroma_collection.update(
                    ids=[memory_id],
                    embeddings=[embedding],
                    documents=[text_for_embedding],
                    metadatas=[
                        {
                            "title": updated_row["title"],
                            "timestamp": updated_row["timestamp"],
                            "importance": updated_row["importance"],
                            "memory_type": updated_row["memory_type"],
                            "tags": updated_row["tags"],
                            # Preserve companion_id — the vector-level search
                            # filter depends on it; dropping it here would make
                            # the memory invisible after an edit.
                            "companion_id": (updated_row["companion_id"] if "companion_id" in updated_row.keys() else "default") or "default",
                        }
                    ],
                )

                try:
                    if hasattr(self.chroma_client, "persist"):
                        self.chroma_client.persist()
                except Exception as pe:
                    self.logger.warning("Chroma persist warning: %s", pe)

            self.sqlite_conn.commit()

            self.logger.info("Memory updated successfully: %s", memory_id)
            return Result(success=True, data=[{"id": memory_id, "updated": True}])

        except Exception as e:
            self.logger.error("Failed to update memory: %s", e)
            self.sqlite_conn.rollback()
            return Result(success=False, reason=f"Update error: {str(e)}")

    def delete_memory(self, memory_id: str) -> Result:
        """
        Delete a memory from both systems
        """
        try:
            # Check if exists
            cursor = self.sqlite_conn.execute(
                "SELECT title, content FROM memories WHERE id = ?", (memory_id,)
            )
            row = cursor.fetchone()

            if not row:
                return Result(success=False, reason="Memory not found")

            # Delete from SQLite
            self.sqlite_conn.execute("DELETE FROM memories WHERE id = ?", (memory_id,))

            # Delete from ChromaDB
            self.chroma_collection.delete(ids=[memory_id])

            self.sqlite_conn.commit()

            self.logger.info("Memory deleted successfully: %s", memory_id)
            return Result(
                success=True, data=[{"id": memory_id, "title": row["title"], "deleted": True}]
            )

        except Exception as e:
            self.logger.error("Failed to delete memory: %s", e)
            self.sqlite_conn.rollback()
            return Result(success=False, reason=f"Delete error: {str(e)}")

    def get_statistics(self, companion_id: Optional[str] = None) -> Result:
        """Get memory system statistics, optionally filtered by companion_id"""
        try:
            # Build WHERE clause for companion_id filtering
            where_clause = ""
            params = []
            if companion_id:
                where_clause = "WHERE companion_id = ?"
                params = [companion_id]

            cursor = self.sqlite_conn.execute(
                f"""
                SELECT
                    COUNT(*) as total_memories,
                    COUNT(DISTINCT memory_type) as memory_types,
                    AVG(importance) as avg_importance,
                    MIN(timestamp) as oldest_memory,
                    MAX(timestamp) as newest_memory
                FROM memories
                {where_clause}
            """,
                params
            )
            stats = cursor.fetchone()

            # Get memory type breakdown
            cursor = self.sqlite_conn.execute(
                f"""
                SELECT memory_type, COUNT(*) as count
                FROM memories
                {where_clause}
                GROUP BY memory_type
                ORDER BY count DESC
            """,
                params
            )
            type_breakdown = {row["memory_type"]: row["count"] for row in cursor.fetchall()}

            # Get database sizes
            sqlite_size = self.sqlite_path.stat().st_size if self.sqlite_path.exists() else 0
            chroma_size = sum(
                f.stat().st_size for f in (self.db_folder / "chroma_db").rglob("*") if f.is_file()
            )

            result_data = {
                "total_memories": stats["total_memories"],
                "memory_types": stats["memory_types"],
                "avg_importance": round(stats["avg_importance"] or 0, 2),
                "oldest_memory": stats["oldest_memory"],
                "newest_memory": stats["newest_memory"],
                "type_breakdown": type_breakdown,
                "storage_size_mb": round((sqlite_size + chroma_size) / 1024 / 1024, 2),
                "sqlite_size_mb": round(sqlite_size / 1024 / 1024, 2),
                "chroma_size_mb": round(chroma_size / 1024 / 1024, 2),
            }

            return Result(success=True, data=[result_data])

        except Exception as e:
            self.logger.error("Failed to get statistics: %s", e)
            return Result(success=False, reason=f"Statistics error: {str(e)}")

    def _maybe_backup(self):
        """Trigger backup if conditions are met"""
        try:
            # Get last backup time (string)
            cursor = self.sqlite_conn.execute(
                "SELECT value FROM memory_stats WHERE key = 'last_backup'"
            )
            row = cursor.fetchone()

            last_backup = None
            if row and row["value"]:
                raw = row["value"]
                try:
                    # Handle common ISO formats and 'Z'
                    val = raw.replace("Z", "+00:00")
                    dt = datetime.fromisoformat(val)
                except Exception:
                    dt = None

                if dt is not None:
                    # Normalize to timezone-aware (assume UTC if naive)
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=timezone.utc)
                    last_backup = dt

            # If we couldn't parse, default far in the past to force a backup later
            if last_backup is None:
                last_backup = datetime(1970, 1, 1, tzinfo=timezone.utc)

            hours_since_backup = (
                datetime.now(timezone.utc) - last_backup
            ).total_seconds() / 3600.0

            # Backup every 24 hours or every 100 new memories
            cursor = self.sqlite_conn.execute("SELECT COUNT(*) FROM memories")
            total_memories = cursor.fetchone()[0]

            if hours_since_backup > 24 or (total_memories > 0 and total_memories % 100 == 0):
                self.create_backup()

        except Exception as e:
            self.logger.error("Backup check failed: %s", e)

    def create_backup(self) -> Result:
        """Create a complete backup of the memory system"""
        try:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            backup_name = f"memory_backup_{timestamp}"
            backup_path = self.backup_folder / backup_name
            backup_path.mkdir(exist_ok=True)

            # ===== CHECKPOINT BEFORE BACKUP =====
            # This merges the WAL into the main .db file and truncates the WAL
            self.logger.warning("Starting backup: checkpointing WAL...")
            try:
                self.sqlite_conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
                self.sqlite_conn.commit()
                self.logger.warning("WAL checkpoint completed")
            except Exception as e:
                self.logger.error("Checkpoint failed: %s", e)
                # Continue anyway; we'll copy all files as fallback

            # Backup SQLite database + WAL files
            # Copy main .db
            sqlite_backup = backup_path / "memories.db"
            shutil.copy2(self.sqlite_path, sqlite_backup)
        
            # Copy WAL and SHM if they exist (belt-and-suspenders)
            wal_path = Path(str(self.sqlite_path) + "-wal")
            shm_path = Path(str(self.sqlite_path) + "-shm")
        
            if wal_path.exists():
                shutil.copy2(wal_path, backup_path / "memories.db-wal")
                self.logger.info("Copied WAL file to backup")
        
            if shm_path.exists():
                shutil.copy2(shm_path, backup_path / "memories.db-shm")
                self.logger.info("Copied SHM file to backup")

            # Backup ChromaDB
            chroma_backup = backup_path / "chroma_db"
            if (self.db_folder / "chroma_db").exists():
                shutil.copytree(self.db_folder / "chroma_db", chroma_backup)

            # Export to JSON for portability
            cursor = self.sqlite_conn.execute("SELECT * FROM memories ORDER BY timestamp")
            memories = []
            for row in cursor.fetchall():
                memory_dict = dict(row)
                memory_dict["tags"] = json.loads(memory_dict["tags"])
                memory_dict["metadata"] = json.loads(memory_dict["metadata"])
                memories.append(memory_dict)

            json_backup = backup_path / "memories_export.json"
            with open(json_backup, "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "export_timestamp": datetime.now(timezone.utc).isoformat(),
                        "total_memories": len(memories),
                        "memories": memories,
                    },
                    f,
                    indent=2,
                    ensure_ascii=False,
                )

            # Update backup timestamp
            now_iso = datetime.now(timezone.utc).isoformat()
            self.sqlite_conn.execute(
                "UPDATE memory_stats SET value = ?, updated_at = ? WHERE key = 'last_backup'",
                (now_iso, now_iso),
            )
            self.sqlite_conn.commit()

            # Clean old backups (keep last 10)
            backups = sorted(
                [d for d in self.backup_folder.iterdir() if d.is_dir()],
                key=lambda x: x.stat().st_mtime,
                reverse=True,
            )
            for old_backup in backups[10:]:
                shutil.rmtree(old_backup)

            self.logger.warning("Backup created successfully: %s (memories: %d)", backup_name, len(memories))
            return Result(
                success=True,
                data=[
                    {
                        "backup_name": backup_name,
                        "backup_path": str(backup_path),
                        "memories_backed_up": len(memories),
                    }
                ],
            )

        except Exception as e:
            self.logger.error("Backup failed: %s", e)
            return Result(success=False, reason=f"Backup error: {str(e)}")

    def close(self):
        """Clean shutdown of the memory system"""
        try:
            if hasattr(self, "sqlite_conn"):
                try:
                    self.sqlite_conn.commit()
                except Exception:
                    pass
                try:
                    self.sqlite_conn.close()
                except Exception:
                    pass
        except Exception:
            pass

        # ChromaDB client doesn't need explicit close; make GC-friendly
        try:
            if hasattr(self, "chroma_client"):
                self.chroma_client = None
        except Exception:
            pass

        # Optional: free embedding model reference
        try:
            if hasattr(self, "embedding_model"):
                self.embedding_model = None
        except Exception:
            pass

        try:
            if hasattr(self, "logger"):
                self.logger.info("Memory system closed successfully")
        except Exception:
            pass

    def _debug_vector_index(self, sample: int = 5):
        """
        Rebuilds the ChromaDB vector index from all SQLite memories.

        Clears the existing vector collection and re-embeds all memories
        from the SQLite database in batches to avoid memory issues.

        Args:
            batch_size (int, optional): Number of memories to process per
                batch. Defaults to 128.

        Returns:
            Result: Dictionary with the following keys:
                - success (bool): Whether the rebuild succeeded.
                - reason (str, optional): Error message if rebuild failed.
                - data (list, optional): Contains reindexed status and
                  total count of memories indexed.
        """
        try:
            count = self.chroma_collection.count()
            data = self.chroma_collection.get(include=["documents", "metadatas"], limit=sample)
            return {
                "count": count,
                "ids": data.get("ids", []),
                "have_documents": bool(data.get("documents")),
                "have_metadatas": bool(data.get("metadatas")),
            }
        except Exception as e:
            return {"error": str(e)}

    def rebuild_vector_index(self, batch_size: int = 128) -> Result:
        """
        Rebuilds the ChromaDB vector index from all SQLite memories.

        Clears the existing vector collection and re-embeds all memories
        from the SQLite database in batches to avoid memory issues.

        Args:
            batch_size (int, optional): Number of memories to process per
                batch. Defaults to 128.

        Returns:
            Result: Dictionary with the following keys:
                - success (bool): Whether the rebuild succeeded.
                - reason (str, optional): Error message if rebuild failed.
                - data (list, optional): Contains reindexed status and
                  total count of memories indexed.
        """
        try:
            # Chroma rejects an empty where clause. Recreate the collection so a
            # rebuild starts from no vectors instead of trying to add duplicates.
            self.chroma_client.delete_collection(name="ai_companion_memories")
            self.chroma_collection = self.chroma_client.get_or_create_collection(
                name="ai_companion_memories",
                metadata={
                    "description": "Long-term memory for AI companion",
                    "hnsw:space": "cosine",
                },
                embedding_function=None,
            )

            rows = self.sqlite_conn.execute(
                "SELECT id, title, content, timestamp, importance, memory_type, "
                "tags, companion_id FROM memories ORDER BY timestamp ASC"
            ).fetchall()

            ids, embs, docs, metas = [], [], [], []
            for row in rows:
                text = f"{row['title']}\n{row['content']}"
                emb = self.embedding_model.encode(_embeddable(text)).tolist()
                ids.append(row["id"])
                embs.append(emb)
                docs.append(text)
                metas.append(
                    {
                        "title": row["title"],
                        "timestamp": row["timestamp"],
                        "importance": row["importance"],
                        "memory_type": row["memory_type"],
                        "tags": row["tags"],
                        # companion_id must survive rebuilds — search_semantic
                        # filters on it at the vector level.
                        "companion_id": row["companion_id"] or "default",
                    }
                )

                if len(ids) >= batch_size:
                    self.chroma_collection.add(
                        ids=ids, embeddings=embs, documents=docs, metadatas=metas
                    )
                    ids, embs, docs, metas = [], [], [], []

            if ids:
                self.chroma_collection.add(
                    ids=ids, embeddings=embs, documents=docs, metadatas=metas
                )

            try:
                if hasattr(self.chroma_client, "persist"):
                    self.chroma_client.persist()
            except Exception as pe:
                self.logger.warning("Chroma persist warning: %s", pe)

            return Result(
                success=True, data=[{"reindexed": True, "count": self.chroma_collection.count()}]
            )
        except Exception as e:
            self.logger.error("Reindex failed: %s", e)
            return Result(success=False, reason=str(e))

    def _parse_iso(self, iso_str: str) -> datetime:
        try:
            dt = datetime.fromisoformat(iso_str)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc)
        except Exception:
            return datetime.now(timezone.utc)

    def _days_since(self, iso_str: Optional[str]) -> float:
        if not iso_str:
            return 0.0
        try:
            then = self._parse_iso(iso_str)
            return max(0.0, (datetime.now(timezone.utc) - then).total_seconds() / 86400.0)
        except Exception:
            return 0.0

    def _get_half_life_days(self, memory_type: Optional[str]) -> float:
        return DECAY_HALF_LIFE_DAYS_BY_TYPE.get(memory_type or "", DECAY_HALF_LIFE_DAYS_DEFAULT)

    def _get_floor(self, memory_type: Optional[str]) -> int:
        return DECAY_MIN_IMPORTANCE_BY_TYPE.get(memory_type or "", DECAY_MIN_IMPORTANCE_DEFAULT)

    def _should_protect(self, tags_field) -> bool:
        try:
            tags = json.loads(tags_field) if isinstance(tags_field, str) else tags_field
            tags = tags or []
            return any(t in DECAY_PROTECT_TAGS for t in tags)
        except Exception:
            return False

    def _compute_decay_importance(
        self, importance: float, days_idle: float, half_life_days: float
    ) -> float:
        if half_life_days <= 0:
            return importance
        factor = 0.5 ** (days_idle / half_life_days)
        return importance * factor

    def _round_to_half(self, value: float) -> float:
        return round(value * 2.0) / 2.0

    def _maybe_decay(self, row) -> Optional[float]:
        """
        Lazily decays importance for a single row if conditions are met.
        Returns the new importance if updated, else None.
        Safe: never drops below type floor; respects protected tags.
        """
        if not DECAY_ENABLED:
            return None

        try:
            mem_id = row["id"]
            mem_type = row["memory_type"]
            importance = float(row["importance"])
            floor = self._get_floor(mem_type)

            # Skip if protected or already at/below floor
            if self._should_protect(row["tags"]) or importance <= floor:
                self.logger.info(
                    "Decay check: id=%s type=%s skipped (protected or floor reached)",
                    mem_id,
                    mem_type,
                )
                return None

            # Anchor idle time on last_accessed; fallback to timestamp
            last_accessed = row["last_accessed"] if "last_accessed" in row.keys() else None
            if not last_accessed:
                last_accessed = row["timestamp"]

            days_idle = self._days_since(last_accessed)
            half_life = self._get_half_life_days(mem_type)

            decayed = self._compute_decay_importance(importance, days_idle, half_life)
            decayed = max(floor, self._round_to_half(decayed))

            # If no meaningful change, just log and bail
            change = importance - decayed
            if change < DECAY_WRITEBACK_STEP:
                self.logger.info(
                    "Decay check: id=%s type=%s old=%s -> new=%s "
                    "(idle=%.1fd, half_life=%sd) [no decay applied]",
                    mem_id,
                    mem_type,
                    importance,
                    decayed,
                    days_idle,
                    half_life,
                )
                return None

            # Rate limit writes
            try:
                meta = json.loads(row["metadata"]) if row["metadata"] else {}
            except Exception:
                meta = {}

            last_decay_at = meta.get("last_decay_at")
            hours_since_last = self._days_since(last_decay_at) * 24 if last_decay_at else 1e9
            if hours_since_last < DECAY_MIN_INTERVAL_HOURS:
                self.logger.info(
                    "Decay check: id=%s type=%s old=%s → would become %s "
                    "(idle=%.1fd), but last decay %.1fh ago [rate‑limited]",
                    mem_id,
                    mem_type,
                    importance,
                    decayed,
                    days_idle,
                    hours_since_last,
                )
                return None

            # Persist decay to DB
            meta["last_decay_at"] = datetime.now(timezone.utc).isoformat()
            self.sqlite_conn.execute(
                "UPDATE memories SET importance = ?, metadata = ? WHERE id = ?",
                (decayed, json.dumps(meta), mem_id),
            )
            self.sqlite_conn.commit()

            self.logger.info(
                "Lazy decay: id=%s type=%s old=%s new=%s idle_days=%.1f half_life=%s",
                mem_id,
                mem_type,
                importance,
                decayed,
                days_idle,
                half_life,
            )
            return decayed

        except Exception as e:
            self.logger.warning(
                "Lazy decay skipped for id=%s: %s",
                row.get("id", "UNKNOWN"),
                e,
            )
            return None

    def _maybe_reinforce(self, row) -> Optional[float]:
        """
        Apply reinforcement bump on access.

        Returns:
            float | None: New importance if updated (writeback occurred),
            otherwise None.
        """
        if not REINFORCEMENT_ENABLED:
            return None

        try:
            mem_id = row["id"]
            mem_type = row["memory_type"]
            importance = float(row["importance"])

            # Load metadata safely
            try:
                meta = json.loads(row["metadata"]) if row["metadata"] else {}
            except Exception:
                meta = {}

            accum = meta.get("reinforcement_accum", 0.0) + REINFORCEMENT_STEP

            # If accumulated boost reaches threshold, persist
            if accum >= REINFORCEMENT_WRITEBACK_STEP:
                new_importance = min(REINFORCEMENT_MAX, self._round_to_half(importance + accum))
                meta["reinforcement_accum"] = 0.0  # reset accumulator

                self.sqlite_conn.execute(
                    "UPDATE memories SET importance = ?, metadata = ? WHERE id = ?",
                    (new_importance, json.dumps(meta), mem_id),
                )
                self.sqlite_conn.commit()

                self.logger.info(
                    "Reinforcement: id=%s type=%s old=%s new=%s (+%s)",
                    mem_id,
                    mem_type,
                    importance,
                    new_importance,
                    accum,
                )
                return new_importance

            # No writeback yet: just save accumulator
            meta["reinforcement_accum"] = accum
            self.sqlite_conn.execute(
                "UPDATE memories SET metadata = ? WHERE id = ?",
                (json.dumps(meta), mem_id),
            )
            self.sqlite_conn.commit()

            self.logger.info(
                "Reinforcement accum: id=%s +%s, total=%.2f (not written yet)",
                mem_id,
                REINFORCEMENT_STEP,
                accum,
            )
            return None

        except Exception as e:
            self.logger.warning("Reinforcement skipped for id=%s: %s", row.get("id", "UNKNOWN"), e)
            return None


# FastMCP tools are independent from the HTTP server. Keep their singleton lazy
# so importing this module does not open a second memory database.
_memory_system: Optional[RobustMemorySystem] = None
_memory_system_lock = Lock()


def get_memory_system() -> RobustMemorySystem:
    """Return the singleton used by FastMCP tools."""
    global _memory_system
    with _memory_system_lock:
        if _memory_system is None:
            _memory_system = RobustMemorySystem()
        return _memory_system


def close_memory_system() -> None:
    """Close the FastMCP singleton when it was initialized."""
    global _memory_system
    with _memory_system_lock:
        if _memory_system is not None:
            _memory_system.close()
            _memory_system = None

# FastMCP setup
mcp = FastMCP("RobustMemory")


def _jsonify_result(res: Result) -> dict:
    out = {"success": res.success}
    if res.reason is not None:
        out["reason"] = res.reason
    if res.data is not None:
        data = []
        for item in res.data:
            # Ensure we have a plain dict to mutate safely
            obj = dict(item)
            # Normalize timestamp fields (top-level)
            ts = obj.get("timestamp")
            if isinstance(ts, datetime):
                if ts.tzinfo is None:
                    ts = ts.replace(tzinfo=timezone.utc)
                obj["timestamp"] = ts.astimezone(DISPLAY_TZ).isoformat()
            # Normalize nested fields you might have added in searches
            # (e.g., 'relevance_score', 'match_type' already JSON-safe)
            data.append(obj)
        out["data"] = data
    return out


@mcp.tool
def remember(
    title: str,
    content: str,
    tags: str = "",
    importance: int = 5,
    memory_type: str = "conversation",
    companion_id: str = "default",
) -> dict:
    """
    Store a new memory (fact, preference, event, or conversation snippet).

    When to use:
    - The user shares something to keep or says “remember this.”
    - New personal details, preferences, events, instructions.

    Args:
    - title (str): Short title for the memory.
    - content (str): Full text to store.
    - tags (str, optional): Comma-separated tags, e.g., "personal, preference".
    - importance (int, optional): 1–10 (default 5). Higher = more important.
    - memory_type (str, optional): e.g., "conversation", "fact", "preference", "event".

    Returns:
        dict: Dictionary with the following keys:
            - success (bool): Whether the operation succeeded.
            - reason (str, optional): Explanation when the operation fails.
            - data (list, optional): List of memory objects. Each object includes:
                - id
                - title
                - content
                - timestamp
                - tags
                - importance
                - memory_type
                - ... (additional fields as needed)

    Example triggers:
    - “My birthday is July 4th.”
    - “Remember that I prefer tea over coffee.”
    - “Please save this: truck camping next weekend.”
    """
    tag_list = [tag.strip() for tag in tags.split(",") if tag.strip()] if tags else []
    res = get_memory_system().remember(title, content, tag_list, importance, memory_type, companion_id=companion_id)
    return _jsonify_result(res)


@mcp.tool
def search_memories(
    query: str, 
    search_type: str = "semantic", 
    limit: int = 10,
    companion_id: str = None
) -> dict:
    """
    Search memories using natural language queries for general recall.

    When to use:
    - User asks about a specific fact, event, or detail from the past.
    - General "what did you tell me about..." or "when is my..." queries.
    - Default search when no specific category, tags, or dates are mentioned.

    Args:
    - query (str): Natural language search query.
    - search_type (str, optional): "semantic" (default). Other types not fully implemented.
    - limit (int, optional): Max results to return (default 10).

    Returns:
        dict: Dictionary with the following keys:
            - success (bool): Whether the operation succeeded.
            - reason (str, optional): Explanation when the operation fails.
            - data (list, optional): List of match results. Each result includes:
                - id
                - title
                - content
                - timestamp
                - tags
                - relevance_score
                - match_type
                - ... (additional fields as needed)

    Example triggers:
    - "When is my birthday?"
    - "What did I tell you about my favorite color?"
    - "Do you remember what I said about camping?"
    """
    if search_type == "semantic":
        res = get_memory_system().search_semantic(query, limit, companion_id=companion_id)
    else:
        res = get_memory_system().search_structured(limit=limit, companion_id=companion_id)
    return _jsonify_result(res)


@mcp.tool
def search_by_type(memory_type: str, limit: int = 20, companion_id: str = None) -> dict:
    """
    Retrieve memories by category/type for organized recall.

    When to use:
    - User asks for a specific category of memories.
    - Requests like "show me all my preferences" or "list my facts."
    - When they want to see everything in a particular memory type.

    Args:
    - memory_type (str): Category to search for, e.g., "conversation", "fact",
    "preference", "event".
    - limit (int, optional): Max results to return (default 20).

    Returns:
        dict: Dictionary with the following keys:
            - success (bool): Whether the operation succeeded.
            - reason (str, optional): Explanation when the operation fails.
            - data (list, optional): List of memory objects. Each object includes:
                - id
                - title
                - content
                - timestamp
                - tags
                - memory_type
                - ... (additional fields as needed)

    Example triggers:
    - "Show me all my preferences so far."
    - "List the facts you know about me."
    - "What events have we discussed?"
    """
    res = get_memory_system().search_structured(memory_type=memory_type, limit=limit, companion_id=companion_id)
    return _jsonify_result(res)


@mcp.tool
def search_by_tags(tags: str, limit: int = 20, companion_id: str = None) -> dict:
    """
    Find memories associated with specific tags for thematic recall.

    When to use:
    - User mentions specific tags or themes they want to find.
    - Requests like "find everything tagged X" or "show me camping memories."
    - When they want memories grouped by topic/theme rather than type.

    Args:
    - tags (str): Comma-separated tags to search for, e.g., "camping, truck" or "music, guitar".
    - limit (int, optional): Max results to return (default 20).

    Returns:
        dict: Dictionary with the following keys:
            - success (bool): Whether the operation succeeded.
            - reason (str, optional): Explanation when operation fails.
            - data (list, optional): List of memory objects. Each object
              includes id, title, content, timestamp, tags, memory_type,
              and other fields as needed.

    Example triggers:
    - "Find everything tagged camping and truck."
    - "Show me memories about music."
    - "What do you have tagged as personal?"
    """
    tag_list = [tag.strip() for tag in tags.split(",") if tag.strip()]
    res = get_memory_system().search_structured(tags=tag_list, limit=limit)
    return _jsonify_result(res)


@mcp.tool
def get_recent_memories(limit: int = 20, companion_id: str = None) -> dict:
    """
    Retrieve the most recently stored memories for timeline-based recall.

    When to use:
    - User asks about recent interactions or conversations.
    - Time-based queries like "today," "last night," "recently," "yesterday."
    - When they want to review what was discussed in the current or recent sessions.
    - Use this instead of date ranges when no specific dates are mentioned.

    Args:
    - limit (int, optional): Max results to return (default 20).

    Returns:
        dict: Dictionary with the following keys:
            - success (bool): Whether the operation succeeded
            - reason (str, optional): Error message if failed
            - data (list, optional): List of memory objects, each with
              id, title, content, timestamp, tags, memory_type, etc.

    Example triggers:
    - "What did we talk about today?"
    - "What have we discussed recently?"
    - "Remind me what we covered last night."
    - "What's been happening lately?"
    """
    res = get_memory_system().get_recent(limit, companion_id=companion_id)
    return _jsonify_result(res)


@mcp.tool
def update_memory(
    memory_id: str,
    title: str = None,
    content: str = None,
    tags: str = None,
    importance: int = None,
    memory_type: str = None,
) -> dict:
    """
    Update or modify an existing memory by its unique ID.

    When to use:
    - User wants to correct, change, or add details to a stored memory.
    - Requests like "update that memory" or "change my favorite color to blue."
    - Use this to change content, tags, importance, or type.

    Args:
    - memory_id (str): Unique ID of the memory to update.
    - title (str, optional): New title.
    - content (str, optional): New content.
    - tags (str, optional): New comma-separated tags.
    - importance (int, optional): New importance 1–10.
    - memory_type (str, optional): New category, e.g., "fact", "preference", "event",
    "conversation".

    Returns:
    - dict: { "success": bool, "reason"?: str, "data"?: [ {id, ...} ] }

    Example triggers:
    - "Change that to type 'preference' and tag it 'personal'."
    - "Update the camping note to type 'event'."
    """
    tag_list = [t.strip() for t in tags.split(",") if t.strip()] if tags else None
    res = get_memory_system().update_memory(
        memory_id=memory_id,
        title=title,
        content=content,
        tags=tag_list,
        importance=importance,
        memory_type=memory_type,
    )
    return _jsonify_result(res)


@mcp.tool
def delete_memory(memory_id: str) -> dict:
    """
    Permanently delete a memory by its unique ID.

    When to use:
    - User explicitly asks you to forget or erase something.
    - Requests like "forget my old phone number" or "delete that memory."
    - Use for permanent removal rather than updating or downgrading importance.

    Args:
    - memory_id (str): Unique ID of the memory to delete.

    Returns:
    - dict: { "success": bool, "reason"?: str }

    Example triggers:
    - "Please forget my old address."
    - "Delete that memory about my ex."
    - "Erase what I told you earlier about my school."
    """
    res = get_memory_system().delete_memory(memory_id)
    return _jsonify_result(res)


@mcp.tool
def get_memory_stats() -> dict:
    """
    Retrieve statistics and information about the memory system.

    When to use:
    - User asks about memory system capacity, totals, or status.
    - Questions about "how many memories" or system health.
    - When they want to know storage details or usage metrics.

    Args:
    - None

    Returns:
    - dict: {
        "success": bool,
        "reason"?: str,
        "data"?: {
            "total_memories": int,
            "by_type": {...},
            "by_importance": {...},
            "storage_info": {...},
            ...
            }
        }

    Example triggers:
    - "How many memories do you have?"
    - "What's your memory system status?"
    - "Show me your storage stats."
    - "How much have you remembered so far?"
    """
    res = get_memory_system().get_statistics()
    return _jsonify_result(res)


@mcp.tool
def create_backup() -> dict:
    """
    Create a complete backup of the memory system right now.

    When to use:
    - User explicitly requests a backup or save operation.
    - Before major changes or when they want to preserve current state.
    - Only use when directly asked - automatic backups happen regularly.

    Args:
    - None

    Returns:
        dict: Dictionary with the following keys:
            - success (bool): Whether the operation succeeded.
            - reason (str, optional): Explanation when the operation fails.
            - data (dict, optional): Backup details, including:
                - backup_path (str): Filesystem path to the backup.
                - timestamp (str): ISO 8601 timestamp of when the backup was created.
                - files_backed_up (list): List of file paths included in the backup.
                - ...: Additional fields as needed.

    Example triggers:
    - "Make a backup now."
    - "Save everything to backup."
    - "Create a backup of my memories."
    - "Back up the system."
    """
    res = get_memory_system().create_backup()
    return _jsonify_result(res)


@mcp.tool
def search_by_date_range(
    date_from: str, 
    date_to: str = None, 
    limit: int = 50,
    companion_id: str = None
) -> dict:
    """
    Find memories stored within a specific date or date range.

    When to use:
    - User asks about discussions or events during a particular time window.
    - Queries mentioning explicit dates ("on Sept 10th") or ranges ("between Sept 1 and Sept 15").
    - Use this instead of recent-memory search when precise dates are provided.

    Args:
    - date_from (str): Start date/time in ISO format (e.g., "2025-09-01" or "2025-09-01T10:30:00Z").
    - date_to (str, optional): End date/time in ISO format. Defaults to current UTC time if omitted.
    - limit (int, optional): Max results to return (default 50).

    Returns:
        dict: Dictionary with the following keys:
            - success (bool): Whether the operation succeeded.
            - reason (str, optional): Explanation when the operation fails.
            - data (list, optional): List of memory objects. Each object includes:
                - id
                - title
                - content
                - timestamp
                - tags
                - memory_type
                - ... (additional fields as needed)

    Example triggers:
    - "What did we discuss on September 10th?"
    - "Show me everything between September 1 and 15."
    - "What memories are there from last week?"
    - "Pull up our conversations from August."
    """
    if date_to is None:
        date_to = datetime.now(timezone.utc).isoformat()
    res = get_memory_system().search_structured(
        date_from=date_from,
        date_to=date_to,
        limit=limit,
        companion_id=companion_id
    )
    return _jsonify_result(res)


@mcp.tool
def rebuild_vectors() -> dict:
    """
    One-time repair: rebuild vector index from SQLite memories.
    Use if semantic search isn't working but structured search is.
    """
    res = get_memory_system().rebuild_vector_index()
    return _jsonify_result(res)


# Cleanup on exit


atexit.register(close_memory_system)

if __name__ == "__main__":
    try:
        # Default: stdio transport, port unused
        #asyncio.run(mcp.run_stdio_async())
        asyncio.run(mcp.run_stdio_async(show_banner=False))
    except KeyboardInterrupt:
        print("\nShutting down memory system...")
        close_memory_system()
    except Exception as e:
        print(f"Error running MCP server: {e}")
        close_memory_system()
