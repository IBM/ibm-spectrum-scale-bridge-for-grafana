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

Unit tests for the peak RSS (VmHWM) reading in processinfo
'''

import unittest
from unittest import mock

from source import processinfo

PROC_STATUS = (
    'Name:\tpython3\n'
    'VmPeak:\t  900000 kB\n'
    'VmHWM:\t  625456 kB\n'
    'VmRSS:\t  126200 kB\n'
    'Threads:\t29\n'
)


class TestRssPeak(unittest.TestCase):

    def test_peak_is_read_from_vmhwm_not_vmrss(self):
        with mock.patch('builtins.open', mock.mock_open(read_data=PROC_STATUS)):
            self.assertEqual(processinfo._proc_rss_peak_mb(1), 610.8)
            self.assertEqual(processinfo._proc_rss_mb(1), 123.2)

    def test_peak_missing_field_returns_none(self):
        with mock.patch('builtins.open', mock.mock_open(read_data='VmRSS:\t100 kB\n')):
            self.assertIsNone(processinfo._proc_rss_peak_mb(1))

    def test_peak_unreadable_returns_none(self):
        with mock.patch('builtins.open', side_effect=OSError):
            self.assertIsNone(processinfo._proc_rss_peak_mb(1))

    def test_collect_process_info_includes_peak(self):
        with mock.patch.object(processinfo, '_proc_rss_mb', return_value=123.2), \
                mock.patch.object(processinfo, '_proc_rss_peak_mb', return_value=610.8), \
                mock.patch.object(processinfo, '_system_total_mb', return_value=None):
            memory = processinfo.collect_process_info()['memory']
        self.assertEqual(memory['rss_mb'], 123.2)
        self.assertEqual(memory['rss_peak_mb'], 610.8)

    def test_collect_process_info_omits_peak_when_unavailable(self):
        with mock.patch.object(processinfo, '_proc_rss_mb', return_value=123.2), \
                mock.patch.object(processinfo, '_proc_rss_peak_mb', return_value=None), \
                mock.patch.object(processinfo, '_system_total_mb', return_value=None):
            memory = processinfo.collect_process_info()['memory']
        self.assertNotIn('rss_peak_mb', memory)


if __name__ == '__main__':
    unittest.main()
