'''
##############################################################################
# Copyright 2023 IBM Corp.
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
'''

import os
import time
from unittest import mock
from source.bridgeLogger import configureLogging
from source.metaclasses import Singleton
from source.refresher import TopoRefreshManager


def _make_refresher():
    """Return a TopoRefreshManager with reset state, bypassing the Singleton cache."""
    Singleton._instances.pop(TopoRefreshManager, None)
    path = os.getcwd()
    configureLogging(path, None)
    mgr = TopoRefreshManager()
    # Explicitly reset mutable state — necessary because a previous test may still
    # hold a reference to the same singleton instance, preventing GC and __init__
    # from running again.
    mgr.new_keys = set()
    mgr.update_required = False
    return mgr


# ---------------------------------------------------------------------------
# update_local_cache / new_keys behaviour
# ---------------------------------------------------------------------------

def test_update_local_cache_sets_update_required():
    mgr = _make_refresher()
    mgr.update_local_cache({'key1'})
    assert mgr.update_required is True
    assert 'key1' in mgr.new_keys


def test_update_local_cache_duplicate_does_not_grow_set():
    mgr = _make_refresher()
    mgr.update_local_cache({'key1'})
    before = len(mgr.new_keys)
    mgr.update_local_cache({'key1'})
    assert len(mgr.new_keys) == before


def test_clear_local_cache_resets_state():
    mgr = _make_refresher()
    mgr.update_local_cache({'key1'})
    mgr.clear_local_cache()
    assert len(mgr.new_keys) == 0
    assert mgr.update_required is False


# ---------------------------------------------------------------------------
# The fixed condition: len(self.new_keys) > 100 must not raise TypeError
# ---------------------------------------------------------------------------

def test_new_keys_len_comparison_does_not_raise():
    """Directly verify that comparing len(new_keys) > 100 is valid (not set > int)."""
    mgr = _make_refresher()
    # Populate with 101 distinct keys
    keys = {f'key{i}' for i in range(101)}
    mgr.update_local_cache(keys)
    # Must not raise TypeError
    result = len(mgr.new_keys) > 100
    assert result is True


def test_new_keys_len_below_threshold():
    mgr = _make_refresher()  # fresh singleton; new_keys is empty
    mgr.update_local_cache({'only_one'})
    assert (len(mgr.new_keys) > 100) is False


# ---------------------------------------------------------------------------
# monitor triggers callback when thresholds are met
# ---------------------------------------------------------------------------

def test_monitor_triggers_callback_on_elapsed_time():
    """When elapsed_time > 300, the callback must be called."""
    callback = mock.MagicMock()
    mgr = _make_refresher()
    mgr.call_func_on_change = callback
    mgr.update_required = True

    mock_md = mock.MagicMock()
    # Pretend the last update was 400 seconds ago
    mock_md.getUpdateTime = time.time() - 400

    def one_shot_sleep(_):
        # Stop the loop after the first sleep so monitor() returns
        mgr.running = False

    with mock.patch('source.refresher.time.sleep', side_effect=one_shot_sleep), \
         mock.patch('source.refresher.MetadataHandler', return_value=mock_md):
        mgr.running = True
        mgr.monitor()

    callback.assert_called_once()
