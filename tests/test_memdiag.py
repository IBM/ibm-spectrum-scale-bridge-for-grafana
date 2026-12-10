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

Unit tests for the on-demand memory diagnostics (memdiag)
'''

import json
import tracemalloc
import unittest
from unittest import mock

import cherrypy

from source import memdiag
from source.stats import HTTPMetricsAPI


class TestMemdiag(unittest.TestCase):

    def tearDown(self):
        if tracemalloc.is_tracing():
            tracemalloc.stop()

    def test_gc_report_structure_and_limit(self):
        big = list(range(5000))  # keep alive: must show up as a large container
        report = memdiag.run('gc', limit=5)
        self.assertGreater(report['tracked_objects'], 0)
        self.assertLessEqual(len(report['top_types_by_count']), 5)
        self.assertLessEqual(len(report['top_types_by_size']), 5)
        self.assertLessEqual(len(report['largest_containers']), 5)
        self.assertTrue(any(c['length'] >= len(big) for c in report['largest_containers']))
        json.dumps(report)  # must be serializable

    def test_tracemalloc_top_without_start(self):
        result = memdiag.run('tracemalloc_top')
        self.assertFalse(result['tracing'])
        self.assertIn('hint', result)

    def test_tracemalloc_lifecycle(self):
        started = memdiag.run('tracemalloc_start', nframes=2)
        self.assertTrue(started['tracing'])
        self.assertFalse(started['already_running'])
        self.assertTrue(memdiag.run('tracemalloc_start')['already_running'])

        keep = [bytes(1000) for _ in range(500)]  # noqa: F841
        top = memdiag.run('tracemalloc_top', limit=3)
        self.assertTrue(top['tracing'])
        self.assertLessEqual(len(top['top_allocations']), 3)
        self.assertGreater(top['traced_current_bytes'], 0)
        json.dumps(top)

        stopped = memdiag.run('tracemalloc_stop')
        self.assertTrue(stopped['was_tracing'])
        self.assertFalse(tracemalloc.is_tracing())
        self.assertFalse(memdiag.run('tracemalloc_stop')['was_tracing'])

    def test_invalid_action(self):
        with self.assertRaises(ValueError):
            memdiag.run('nope')

    def test_invalid_limit_and_nframes(self):
        for kwargs in ({'limit': 0}, {'limit': memdiag.MAX_LIMIT + 1},
                       {'nframes': 0}, {'nframes': memdiag.MAX_NFRAMES + 1}):
            with self.assertRaises(ValueError):
                memdiag.run('gc', **kwargs)


class TestInternalStatsMemoryDiagEndpoint(unittest.TestCase):

    def setUp(self):
        self.api = HTTPMetricsAPI(mock.MagicMock())

    def tearDown(self):
        if tracemalloc.is_tracing():
            tracemalloc.stop()

    def _get(self, **params):
        with mock.patch.object(cherrypy.request, 'script_name', '/internal_stats', create=True), \
                mock.patch.object(cherrypy.response, 'headers', {}):
            return self.api.GET(**params)

    def test_gc_via_endpoint_returns_json(self):
        body = json.loads(self._get(memory_diag='gc', limit='3'))
        self.assertIn('top_types_by_count', body)
        self.assertLessEqual(len(body['top_types_by_count']), 3)

    def test_unknown_action_is_400(self):
        with self.assertRaises(cherrypy.HTTPError) as ctx:
            self._get(memory_diag='bogus')
        self.assertEqual(ctx.exception.status, 400)

    def test_non_integer_limit_is_400(self):
        with self.assertRaises(cherrypy.HTTPError) as ctx:
            self._get(memory_diag='gc', limit='abc')
        self.assertEqual(ctx.exception.status, 400)

    def test_default_response_unchanged_without_memory_diag(self):
        body = json.loads(self._get(format='json'))
        self.assertIn('total_requests', body)
        self.assertNotIn('top_types_by_count', body)


if __name__ == '__main__':
    unittest.main()
