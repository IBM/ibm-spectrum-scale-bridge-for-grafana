'''
##############################################################################
# Copyright 2026 IBM Corp.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
# http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
##############################################################################

On-demand memory diagnostics for a running bridge process.

Nothing in this module runs unless it is called explicitly (via
/internal_stats?memory_diag=<action>), so there is no overhead by default.

Actions:
    gc                  Snapshot of the objects tracked by the garbage collector:
                        top object types by count and by (shallow) size, plus the
                        largest containers (list/dict/set/deque/tuple) by length.
                        Note: only container objects are tracked by the gc. Large
                        str/bytes/int objects (for example response bodies) are
                        NOT visible here - use tracemalloc for those.
    tracemalloc_start   Start tracing allocations (adds CPU and memory overhead).
    tracemalloc_top     Top allocation sites since tracemalloc_start.
    tracemalloc_stop    Stop tracing and free the trace data.
'''

import gc
import heapq
import reprlib
import sys
import time
import tracemalloc
from collections import Counter, deque
from itertools import islice
from typing import Any, Dict, List

ACTIONS = ('gc', 'tracemalloc_start', 'tracemalloc_top', 'tracemalloc_stop')

DEFAULT_LIMIT = 25
MAX_LIMIT = 1000
DEFAULT_NFRAMES = 1
MAX_NFRAMES = 25

_CONTAINER_TYPES = (list, dict, set, frozenset, deque, tuple)
_PREVIEW_ITEMS = 3


def _preview(obj: Any) -> List[str]:
    """Short, bounded description of the first items of a container."""
    try:
        return [reprlib.repr(item) for item in islice(obj, _PREVIEW_ITEMS)]
    except Exception:
        # container was mutated by another thread while iterating
        return []


def gc_report(limit: int = DEFAULT_LIMIT) -> Dict[str, Any]:
    """Report the top object types and the largest containers tracked by the gc."""
    started = time.perf_counter()
    objs = gc.get_objects()
    counts: Counter = Counter()
    sizes: Counter = Counter()
    for obj in objs:
        name = type(obj).__name__
        counts[name] += 1
        try:
            sizes[name] += sys.getsizeof(obj)
        except TypeError:
            pass

    largest = heapq.nlargest(limit, (o for o in objs if type(o) in _CONTAINER_TYPES), key=len)
    containers = [{'type': type(o).__name__, 'length': len(o), 'first_items': _preview(o)}
                  for o in largest]
    tracked = len(objs)
    del objs, largest

    return {
        'tracked_objects': tracked,
        'allocated_blocks': sys.getallocatedblocks(),
        'gc_counts': list(gc.get_count()),
        'gc_stats': gc.get_stats(),
        'top_types_by_count': [{'type': t, 'count': c} for t, c in counts.most_common(limit)],
        'top_types_by_size': [{'type': t, 'shallow_bytes': s, 'count': counts[t]}
                              for t, s in sizes.most_common(limit)],
        'largest_containers': containers,
        'duration_seconds': round(time.perf_counter() - started, 3),
        'note': 'gc tracks container objects only; large str/bytes are not listed (use tracemalloc). '
                'Sizes are shallow (sys.getsizeof) and do not include referenced objects.',
    }


def tracemalloc_start(nframes: int = DEFAULT_NFRAMES) -> Dict[str, Any]:
    """Start tracing memory allocations; no-op if already tracing."""
    if tracemalloc.is_tracing():
        return {'tracing': True, 'already_running': True, 'nframes': tracemalloc.get_traceback_limit()}
    tracemalloc.start(nframes)
    return {'tracing': True, 'already_running': False, 'nframes': nframes,
            'note': 'Only allocations made after this point are traced. Tracing adds CPU and memory overhead; '
                    'call tracemalloc_stop when finished.'}


def tracemalloc_stop() -> Dict[str, Any]:
    """Stop tracing and free the trace data."""
    was_tracing = tracemalloc.is_tracing()
    if was_tracing:
        tracemalloc.stop()
    return {'tracing': False, 'was_tracing': was_tracing}


def tracemalloc_top(limit: int = DEFAULT_LIMIT) -> Dict[str, Any]:
    """Top allocation sites (grouped by file and line) since tracemalloc_start."""
    if not tracemalloc.is_tracing():
        return {'tracing': False,
                'hint': 'Call memory_diag=tracemalloc_start first, let the bridge run, then call tracemalloc_top.'}
    current, peak = tracemalloc.get_traced_memory()
    snapshot = tracemalloc.take_snapshot().filter_traces((
        tracemalloc.Filter(False, tracemalloc.__file__),
        tracemalloc.Filter(False, '<frozen importlib._bootstrap>'),
        tracemalloc.Filter(False, '<frozen importlib._bootstrap_external>'),
    ))
    top = []
    for stat in snapshot.statistics('lineno')[:limit]:
        frame = stat.traceback[0]
        top.append({'file': frame.filename, 'line': frame.lineno,
                    'size_bytes': stat.size, 'count': stat.count})
    return {'tracing': True,
            'traced_current_bytes': current,
            'traced_peak_bytes': peak,
            'top_allocations': top}


def run(action: str, limit: int = DEFAULT_LIMIT, nframes: int = DEFAULT_NFRAMES) -> Dict[str, Any]:
    """Run one diagnostics action. Raises ValueError for an unknown action or a bad parameter."""
    if action not in ACTIONS:
        raise ValueError(f"Unsupported memory_diag '{action}'. Supported: {', '.join(ACTIONS)}")
    if not 1 <= limit <= MAX_LIMIT:
        raise ValueError(f"Parameter 'limit' must be between 1 and {MAX_LIMIT}")
    if not 1 <= nframes <= MAX_NFRAMES:
        raise ValueError(f"Parameter 'nframes' must be between 1 and {MAX_NFRAMES}")
    if action == 'gc':
        return gc_report(limit)
    if action == 'tracemalloc_start':
        return tracemalloc_start(nframes)
    if action == 'tracemalloc_stop':
        return tracemalloc_stop()
    return tracemalloc_top(limit)
