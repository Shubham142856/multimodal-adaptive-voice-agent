"""Semantic memory store using ChromaDB for novelty scoring and contradiction detection.

Provides two uncertainty components:
    - U_semantic: cosine distance from current turn embedding to caller's memory cluster
    - U_memory:   contradiction probability of a new fact against stored tool-verified facts

Architecture ref: audio.architecture.md §Vector Memory
"""

import logging
from typing import List, Optional, Tuple

logger = logging.getLogger(__name__)

# Minimum stored embeddings before novelty scoring is meaningful
MIN_MEMORY_EVENTS: int = 3

# Cosine similarity threshold below which a new fact "contradicts" a stored fact
CONTRADICTION_THRESHOLD: float = 0.15


class SemanticMemoryStore:
    """ChromaDB-backed semantic memory for a single caller.

    Maintains two ChromaDB collections per caller:
        - ``{caller_id}_turns``   : rolling embeddings of every turn transcript
        - ``{caller_id}_verified``: only tool_verified / human_override facts

    Novelty is scored against the turn collection.
    Contradiction is checked against the verified collection only.
    """

    def __init__(self, chroma_path: str = "./data/chroma_db") -> None:
        self.chroma_path = chroma_path
        self._client = None
        self._embedding_fn = None

    # ── Lazy initialization ────────────────────────────────────────────────

    def _get_client(self):
        if self._client is None:
            try:
                import chromadb  # type: ignore
                self._client = chromadb.PersistentClient(path=self.chroma_path)
                logger.info("ChromaDB client initialized at %s", self.chroma_path)
            except ImportError as exc:
                raise RuntimeError(
                    "chromadb is not installed. Run: pip install chromadb"
                ) from exc
        return self._client

    def _get_embedding_fn(self):
        """Return ChromaDB's default embedding function (sentence-transformers)."""
        if self._embedding_fn is None:
            try:
                from chromadb.utils import embedding_functions  # type: ignore
                self._embedding_fn = (
                    embedding_functions.DefaultEmbeddingFunction()
                )
            except Exception as exc:
                logger.warning("Embedding function unavailable: %s", exc)
                self._embedding_fn = None
        return self._embedding_fn

    def _turns_collection(self, caller_id: str):
        """Get or create the turns embedding collection for a caller."""
        client = self._get_client()
        ef = self._get_embedding_fn()
        name = f"turns_{caller_id.replace('-', '_')}"
        return client.get_or_create_collection(
            name=name,
            embedding_function=ef,
            metadata={"hnsw:space": "cosine"},
        )

    def _verified_collection(self, caller_id: str):
        """Get or create the verified-facts collection for a caller."""
        client = self._get_client()
        ef = self._get_embedding_fn()
        name = f"verified_{caller_id.replace('-', '_')}"
        return client.get_or_create_collection(
            name=name,
            embedding_function=ef,
            metadata={"hnsw:space": "cosine"},
        )

    # ── Storing memories ───────────────────────────────────────────────────

    def add_turn(
        self,
        caller_id: str,
        call_id: str,
        turn_index: int,
        text: str,
        provenance: str = "user_claim",
    ) -> None:
        """Store a turn transcript embedding in the caller's turn collection."""
        if not text.strip():
            return
        try:
            collection = self._turns_collection(caller_id)
            doc_id = f"{call_id}_turn_{turn_index}"
            collection.upsert(
                ids=[doc_id],
                documents=[text],
                metadatas=[{
                    "call_id": call_id,
                    "turn_index": turn_index,
                    "provenance": provenance,
                }],
            )
        except Exception as exc:
            logger.warning("Failed to store turn embedding: %s", exc)

    def add_verified_fact(
        self,
        caller_id: str,
        call_id: str,
        fact_id: str,
        text: str,
    ) -> None:
        """Store a tool-verified or human-override fact for contradiction checking."""
        if not text.strip():
            return
        try:
            collection = self._verified_collection(caller_id)
            collection.upsert(
                ids=[fact_id],
                documents=[text],
                metadatas=[{"call_id": call_id}],
            )
        except Exception as exc:
            logger.warning("Failed to store verified fact: %s", exc)

    # ── Novelty Scoring (U_semantic) ───────────────────────────────────────

    def compute_novelty(self, caller_id: str, text: str) -> float:
        """Compute U_semantic ∈ [0, 1] — semantic distance from caller's memory.

        A high score means the turn is semantically novel (distant from anything
        in the caller's memory cluster).  Returns 0.5 if fewer than
        MIN_MEMORY_EVENTS are stored.

        The ChromaDB cosine distance is already in [0, 2]; we normalise to [0, 1].
        """
        if not text.strip():
            return 0.5

        try:
            collection = self._turns_collection(caller_id)
            count = collection.count()
            if count < MIN_MEMORY_EVENTS:
                return 0.5   # neutral — insufficient history

            results = collection.query(
                query_texts=[text],
                n_results=min(5, count),
                include=["distances"],
            )
            distances = results["distances"][0]  # list of cosine distances
            if not distances:
                return 0.5

            # Mean of top-k distances normalised to [0, 1]
            # ChromaDB cosine distance ∈ [0, 2]; typical useful range ≈ [0, 1]
            mean_distance = sum(distances) / len(distances)
            u_semantic = min(1.0, mean_distance)
            return round(u_semantic, 4)

        except Exception as exc:
            logger.warning("Novelty scoring error: %s", exc)
            return 0.5

    # ── Contradiction Detection (U_memory) ────────────────────────────────

    def compute_contradiction_score(
        self, caller_id: str, new_claim: str
    ) -> Tuple[float, Optional[str]]:
        """Check if new_claim contradicts any tool-verified fact.

        Returns:
            (contradiction_score ∈ [0, 1], conflicting_fact_id or None)

        A score near 1.0 means the new claim is very dissimilar to a stored
        verified fact with a semantically related topic — suggesting potential
        contradiction.  A score near 0 means no contradiction detected.
        """
        if not new_claim.strip():
            return 0.0, None

        try:
            collection = self._verified_collection(caller_id)
            count = collection.count()
            if count == 0:
                return 0.0, None

            results = collection.query(
                query_texts=[new_claim],
                n_results=min(3, count),
                include=["distances", "ids"],
            )
            distances = results["distances"][0]
            ids = results["ids"][0]

            if not distances:
                return 0.0, None

            # Closest verified fact
            min_dist = min(distances)
            closest_id = ids[distances.index(min_dist)]

            # A very LOW distance means the claim is SIMILAR to a verified fact —
            # probably consistent.  A MODERATE distance (0.15–0.6) on a topic
            # that IS related suggests possible contradiction.
            # We treat distances above 0.8 as "unrelated topic, not a contradiction".
            if min_dist > 0.8:
                return 0.0, None   # unrelated topic
            elif min_dist < CONTRADICTION_THRESHOLD:
                return 0.0, None   # highly similar → consistent
            else:
                # Normalise the contradiction score: peaks around distance 0.5
                score = min(1.0, (min_dist - CONTRADICTION_THRESHOLD) / 0.65)
                return round(score, 4), closest_id

        except Exception as exc:
            logger.warning("Contradiction check error: %s", exc)
            return 0.0, None

    # ── Retrieval (RAG) ────────────────────────────────────────────────────

    def retrieve_relevant_context(
        self, caller_id: str, query: str, n_results: int = 5
    ) -> List[dict]:
        """Retrieve the top-k most semantically relevant turns for RAG context."""
        if not query.strip():
            return []

        try:
            collection = self._turns_collection(caller_id)
            count = collection.count()
            if count == 0:
                return []

            results = collection.query(
                query_texts=[query],
                n_results=min(n_results, count),
                include=["documents", "distances", "metadatas"],
            )
            items = []
            for doc, dist, meta in zip(
                results["documents"][0],
                results["distances"][0],
                results["metadatas"][0],
            ):
                items.append({
                    "text": doc,
                    "distance": round(dist, 4),
                    "metadata": meta,
                })
            return items

        except Exception as exc:
            logger.warning("Context retrieval error: %s", exc)
            return []

    # ── Retrieval Entropy (U_retrieval) ───────────────────────────────────

    def compute_retrieval_entropy(self, caller_id: str, query: str) -> float:
        """Compute U_retrieval ∈ [0, 1] — entropy over top-k retrieval distances.

        High entropy = distances are spread out = uncertain which memory is relevant.
        Low entropy  = one memory clearly dominates = confident retrieval.

        Formula: entropy(softmax(-distances)) / ln(k)
        """
        if not query.strip():
            return 0.5

        try:
            collection = self._turns_collection(caller_id)
            count = collection.count()
            if count < MIN_MEMORY_EVENTS:
                return 0.5

            k = min(5, count)
            results = collection.query(
                query_texts=[query],
                n_results=k,
                include=["distances"],
            )
            distances = results["distances"][0]
            if len(distances) < 2:
                return 0.0

            import math
            # Softmax over negative distances (lower dist = higher weight)
            neg_d = [-d for d in distances]
            max_neg = max(neg_d)
            exp_vals = [math.exp(v - max_neg) for v in neg_d]
            total = sum(exp_vals)
            probs = [e / total for e in exp_vals]

            # Shannon entropy normalised by ln(k)
            entropy = -sum(p * math.log(p + 1e-12) for p in probs)
            max_entropy = math.log(k)
            u_retrieval = entropy / max_entropy if max_entropy > 0 else 0.5
            return round(min(1.0, u_retrieval), 4)

        except Exception as exc:
            logger.warning("Retrieval entropy error: %s", exc)
            return 0.5
