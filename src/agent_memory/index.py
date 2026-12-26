"""Persistent inverted index sidecar for fast BM25 and TF-IDF recall.

The JSONL store stays the source of truth. Next to it, recall keeps a
compact binary ``<store>.index.bin`` sidecar with token postings,
stemmed postings, document lengths and TF-IDF document norms, so a
query only scores candidate notes instead of retokenising every note
and a cold CLI start parses arrays instead of a multi-megabyte JSON
document. The older ``<store>.index.json`` sidecar is still read
once and migrated. The sidecar is keyed by the store file size and
modification time plus the record count; any mismatch, corruption or
write failure silently falls back to the plain full scan in
``search``. Encrypted stores never get an index: callers only pass a
store path for plain stores.
"""

from __future__ import annotations

import bisect
import json
import math
import os
import struct
import sys
from array import array
from pathlib import Path

from . import search as search_mod
from . import store as store_mod

_VERSION = 2
_MAGIC = b"AMMI"
# magic, version, store size, store mtime_ns, record count, avg doc len
_HEADER = struct.Struct("<4sBQqId")
_cache: dict = {}


def index_path(store_path) -> Path:
    path = Path(store_path)
    return path.with_name(path.name + ".index.bin")


def legacy_index_path(store_path) -> Path:
    path = Path(store_path)
    return path.with_name(path.name + ".index.json")


def _fingerprint(store_path, records: list) -> dict | None:
    path = Path(store_path)
    if store_mod.is_sqlite(path):
        # A committed edit can change tokens without changing the row count
        # or the main database file. Scan the loaded records until SQLite
        # checkpoints the WAL and the main file is usable as a cache key.
        try:
            if path.with_name(path.name + "-wal").stat().st_size:
                return None
        except FileNotFoundError:
            pass
        except OSError:
            return None
    try:
        stat = path.stat()
    except OSError:
        return None
    return {"size": stat.st_size, "mtime_ns": stat.st_mtime_ns, "count": len(records)}


def _build(records: list, fingerprint: dict) -> dict:
    postings: dict = {}
    stem_postings: dict = {}
    doc_lens = array("i")
    stem_docs = []
    for pos, record in enumerate(records):
        doc = search_mod._record_tokens(record)
        doc_lens.append(len(doc))
        counts: dict = {}
        for token in doc:
            counts[token] = counts.get(token, 0) + 1
        for token, tf in counts.items():
            postings.setdefault(token, array("i")).extend((pos, tf))
        stem_counts: dict = {}
        for token in doc:
            stem = search_mod._stem(token)
            stem_counts[stem] = stem_counts.get(stem, 0) + 1
        stem_docs.append(stem_counts)
        for stem, tf in stem_counts.items():
            stem_postings.setdefault(stem, array("i")).extend((pos, tf))
    total = len(records)
    doc_norms = array("d")
    for stem_counts in stem_docs:
        norm_sq = 0.0
        for stem, tf in stem_counts.items():
            df = len(stem_postings[stem]) // 2
            weight = (1 + math.log(tf)) * math.log(1 + total / df)
            norm_sq += weight * weight
        doc_norms.append(math.sqrt(norm_sq))
    return {
        "version": _VERSION,
        "fingerprint": fingerprint,
        "postings": postings,
        "stem_postings": stem_postings,
        "vocab": sorted(postings),
        "doc_lens": doc_lens,
        "doc_norms": doc_norms,
        "avg_len": sum(doc_lens) / len(doc_lens) if doc_lens else 0.0,
        "migrate": False,
    }


def _section_bytes(postings: dict) -> bytes:
    parts = [struct.pack("<I", len(postings))]
    for term in sorted(postings):
        encoded = term.encode("utf-8")
        pairs = postings[term]
        if sys.byteorder == "big":
            pairs = array("i", pairs)
            pairs.byteswap()
        parts.append(struct.pack("<HI", len(encoded), len(pairs) // 2))
        parts.append(encoded)
        parts.append(pairs.tobytes())
    return b"".join(parts)


def _serialise(index: dict) -> bytes:
    fingerprint = index["fingerprint"]
    doc_lens = index["doc_lens"]
    doc_norms = index["doc_norms"]
    if sys.byteorder == "big":
        doc_lens = array("i", doc_lens)
        doc_lens.byteswap()
        doc_norms = array("d", doc_norms)
        doc_norms.byteswap()
    return b"".join(
        [
            _HEADER.pack(
                _MAGIC,
                _VERSION,
                fingerprint["size"],
                fingerprint["mtime_ns"],
                fingerprint["count"],
                index["avg_len"],
            ),
            doc_lens.tobytes(),
            doc_norms.tobytes(),
            _section_bytes(index["postings"]),
            _section_bytes(index["stem_postings"]),
        ]
    )


def _parse_section(raw: bytes, offset: int) -> tuple:
    (term_count,) = struct.unpack_from("<I", raw, offset)
    offset += 4
    postings = {}
    vocab = []
    for _ in range(term_count):
        term_len, pair_count = struct.unpack_from("<HI", raw, offset)
        offset += 6
        term = raw[offset : offset + term_len].decode("utf-8")
        offset += term_len
        pairs = array("i")
        pairs.frombytes(raw[offset : offset + pair_count * 8])
        if len(pairs) != pair_count * 2:
            raise ValueError("truncated postings")
        if sys.byteorder == "big":
            pairs.byteswap()
        offset += pair_count * 8
        postings[term] = pairs
        vocab.append(term)
    return postings, vocab, offset


def _parse_binary(raw: bytes, fingerprint: dict) -> dict | None:
    try:
        magic, version, size, mtime_ns, count, avg_len = _HEADER.unpack_from(raw)
        if magic != _MAGIC or version != _VERSION:
            return None
        if (size, mtime_ns, count) != (
            fingerprint["size"],
            fingerprint["mtime_ns"],
            fingerprint["count"],
        ):
            return None
        offset = _HEADER.size
        doc_lens = array("i")
        doc_lens.frombytes(raw[offset : offset + count * 4])
        offset += count * 4
        doc_norms = array("d")
        doc_norms.frombytes(raw[offset : offset + count * 8])
        offset += count * 8
        if len(doc_lens) != count or len(doc_norms) != count:
            return None
        if sys.byteorder == "big":
            doc_lens.byteswap()
            doc_norms.byteswap()
        postings, vocab, offset = _parse_section(raw, offset)
        stem_postings, _stem_vocab, offset = _parse_section(raw, offset)
        return {
            "version": _VERSION,
            "fingerprint": fingerprint,
            "postings": postings,
            "stem_postings": stem_postings,
            "vocab": vocab,
            "doc_lens": doc_lens,
            "doc_norms": doc_norms,
            "avg_len": avg_len,
            "migrate": False,
        }
    except (struct.error, UnicodeDecodeError, ValueError):
        return None


def _parse_legacy(raw: bytes, fingerprint: dict, total: int) -> dict | None:
    try:
        loaded = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(loaded, dict) or loaded.get("version") != 1:
        return None
    if loaded.get("fingerprint") != fingerprint:
        return None
    if len(loaded.get("doc_lens", [])) != total:
        return None
    try:
        postings = {
            term: array("i", [value for pair in pairs for value in pair])
            for term, pairs in loaded["postings"].items()
        }
        stem_postings = {
            term: array("i", [value for pair in pairs for value in pair])
            for term, pairs in loaded["stem_postings"].items()
        }
        doc_lens = array("i", loaded["doc_lens"])
        doc_norms = array("d", loaded["doc_norms"])
    except (KeyError, TypeError, ValueError):
        return None
    return {
        "version": _VERSION,
        "fingerprint": fingerprint,
        "postings": postings,
        "stem_postings": stem_postings,
        "vocab": sorted(postings),
        "doc_lens": doc_lens,
        "doc_norms": doc_norms,
        "avg_len": sum(doc_lens) / len(doc_lens) if doc_lens else 0.0,
        "migrate": True,
    }


def _save(store_path, index: dict) -> None:
    path = index_path(store_path)
    try:
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_bytes(_serialise(index))
        os.replace(tmp, path)
        legacy_index_path(store_path).unlink(missing_ok=True)
    except OSError:
        pass


_resolved_paths: dict = {}


def _cache_key_path(store_path) -> str:
    """Absolute store path for the in-process cache key, memoised.

    Resolving the path on every recall walks the filesystem; the
    same store path string from the same working directory always
    resolves the same way within a process.
    """
    raw = str(store_path)
    cache_key = (os.getcwd(), raw)
    resolved = _resolved_paths.get(cache_key)
    if resolved is None:
        if len(_resolved_paths) > 128:
            _resolved_paths.clear()
        resolved = os.path.abspath(raw)
        _resolved_paths[cache_key] = resolved
    return resolved


def load_or_build(store_path, records: list) -> dict | None:
    """Return the index for `records`, or None to fall back to full scan."""
    fingerprint = _fingerprint(store_path, records)
    if fingerprint is None or not records:
        return None
    key = (
        _cache_key_path(store_path),
        fingerprint["size"],
        fingerprint["mtime_ns"],
        fingerprint["count"],
    )
    cached = _cache.get(key)
    if cached is not None:
        return cached
    data = None
    for path, parser in (
        (index_path(store_path), lambda raw: _parse_binary(raw, fingerprint)),
        (legacy_index_path(store_path), lambda raw: _parse_legacy(raw, fingerprint, len(records))),
    ):
        try:
            data = parser(path.read_bytes())
        except OSError:
            data = None
        if data is not None:
            break
    if data is None:
        data = _build(records, fingerprint)
        _save(store_path, data)
    elif data["migrate"]:
        data["migrate"] = False
        _save(store_path, data)
    _cache.clear()
    _cache[key] = data
    return data


def exact_counts(index: dict, total: int, query_tokens: list) -> list:
    """Exact-token match counts from postings, for ranking tie-breaks."""
    counts = [0] * total
    postings = index["postings"]
    for term in dict.fromkeys(query_tokens):
        pairs = postings.get(term)
        if pairs:
            for j in range(0, len(pairs), 2):
                counts[pairs[j]] += 1
    return counts


_LOG1P_TABLE = [1.0 + math.log(tf) for tf in range(1, 65)]


def _log1p_tf(tf: int) -> float:
    """1 + ln(tf) for a term frequency, tabled for the common range."""
    if tf <= len(_LOG1P_TABLE):
        return _LOG1P_TABLE[tf - 1]
    return 1.0 + math.log(tf)


def bm25_scores(index: dict, total: int, query_tokens: list) -> list:
    """BM25 scores from postings, identical maths to search.bm25_scores."""
    scores = [0.0] * total
    terms = list(dict.fromkeys(query_tokens))
    doc_lens = index["doc_lens"]
    if not total or not terms or not doc_lens:
        return scores
    avg_len = index["avg_len"]
    if avg_len == 0:
        return scores
    postings = index["postings"]
    vocab = index["vocab"]
    # Prefix-expanded term frequencies repeat across queries (common
    # question words especially), so they are cached on the index
    # object, bounded and cleared when full. Scoring only reads the
    # cached dict, never mutates it.
    term_cache = index.get("bm25_term_cache")
    if term_cache is None:
        term_cache = {}
        index["bm25_term_cache"] = term_cache
    for term in terms:
        frequencies = term_cache.get(term)
        if frequencies is not None:
            pass
        else:
            frequencies = {}
            if len(term) < 3:
                pairs = postings.get(term)
                if pairs:
                    for j in range(0, len(pairs), 2):
                        frequencies[pairs[j]] = pairs[j + 1]
            else:
                start = bisect.bisect_left(vocab, term)
                # Index loop, not vocab[start:]: slicing copies every
                # remaining vocabulary entry for each query term even
                # though only the prefix range is read.
                for vocab_pos in range(start, len(vocab)):
                    token = vocab[vocab_pos]
                    if not token.startswith(term):
                        break
                    pairs = postings[token]
                    for j in range(0, len(pairs), 2):
                        pos = pairs[j]
                        frequencies[pos] = frequencies.get(pos, 0) + pairs[j + 1]
        if term not in term_cache:
            if len(term_cache) >= 256:
                term_cache.clear()
            term_cache[term] = frequencies
        if not frequencies:
            continue
        df = len(frequencies)
        idf = math.log(1 + (total - df + 0.5) / (df + 0.5))
        # Per-note length norms depend only on the index, so they are
        # computed once and kept on the in-process index object
        # instead of dividing by the average length for every
        # candidate note of every query term.
        norms = index.get("bm25_norms")
        if norms is None:
            norms = array(
                "d",
                (
                    1 - search_mod.BM25_B + search_mod.BM25_B * length / avg_len
                    for length in doc_lens
                ),
            )
            index["bm25_norms"] = norms
        numerator = idf * (search_mod.BM25_K1 + 1)
        k1 = search_mod.BM25_K1
        for pos, tf in frequencies.items():
            scores[pos] += numerator * tf / (tf + k1 * norms[pos])
    return scores


def tfidf_scores(index: dict, total: int, query_tokens: list) -> list:
    """TF-IDF cosine scores from postings, identical to search.tfidf_scores."""
    scores = [0.0] * total
    if not total or not query_tokens:
        return scores
    stem_postings = index["stem_postings"]
    query_counts: dict = {}
    for token in query_tokens:
        stem = search_mod._stem(token)
        query_counts[stem] = query_counts.get(stem, 0) + 1

    idf_by_stem = {}
    for stem in query_counts:
        pairs = stem_postings.get(stem)
        df = len(pairs) // 2 if pairs else total
        idf_by_stem[stem] = math.log(1 + total / df)

    query_vec = {stem: _log1p_tf(count) * idf_by_stem[stem] for stem, count in query_counts.items()}
    query_norm = math.sqrt(sum(w * w for w in query_vec.values()))
    if query_norm == 0:
        return scores
    dots: dict = {}
    for stem, q_weight in query_vec.items():
        pairs = stem_postings.get(stem)
        if not pairs:
            continue
        factor = q_weight * idf_by_stem[stem]
        for j in range(0, len(pairs), 2):
            pos = pairs[j]
            dots[pos] = dots.get(pos, 0.0) + factor * _log1p_tf(pairs[j + 1])
    doc_norms = index["doc_norms"]
    for pos, dot in dots.items():
        if doc_norms[pos]:
            scores[pos] = dot / (query_norm * doc_norms[pos])
    return scores


def link_neighbours(index: dict, records: list) -> dict:
    """Explicit-link neighbour map, built once per loaded index.

    The map is kept on the in-process index object only; it is never
    serialised into the sidecar. The index is already keyed by the
    store fingerprint, so a changed store loads a fresh index and
    the cached map cannot outlive the records it was built from.
    """
    neighbours = index.get("neighbours")
    if neighbours is None:
        neighbours = search_mod.link_neighbours(records)
        index["neighbours"] = neighbours
    return neighbours


def exact_count_map(index: dict, query_tokens: list) -> dict:
    """Exact-token match counts by record position, matches only.

    Same counts as `exact_counts` without allocating a zero-filled
    list over the whole store for the hybrid name boost, which only
    ever touches records that matched a name.
    """
    counts: dict = {}
    postings = index["postings"]
    for term in dict.fromkeys(query_tokens):
        pairs = postings.get(term)
        if pairs:
            for j in range(0, len(pairs), 2):
                pos = pairs[j]
                counts[pos] = counts.get(pos, 0) + 1
    return counts


def superseded_ids(index: dict, records: list) -> set:
    """Outdated note ids, built once per loaded index.

    Kept on the in-process index object like `link_neighbours`; the
    store fingerprint keys the index, so a changed store reloads it.
    """
    outdated = index.get("superseded_ids")
    if outdated is None:
        from . import conflict as conflict_mod

        outdated = conflict_mod.superseded_ids(records)
        index["superseded_ids"] = outdated
    return outdated


def record_epochs(index: dict, records: list) -> list:
    """Parsed note epochs aligned with `records`, built once per index."""
    epochs = index.get("record_epochs")
    if epochs is None:
        epochs = [search_mod._record_epoch(record) for record in records]
        index["record_epochs"] = epochs
    return epochs
