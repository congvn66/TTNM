from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
import pytest
from report_qa.infrastructure.observability import (
    begin_timings,
    reset_timings,
    measure,
    Timings,
)


def test_timing_scope_counts_errors_and_rejects_arbitrary_labels():
    metrics, token = begin_timings()
    try:
        with measure("sql"):
            pass
        with pytest.raises(ValueError):
            with measure("provider"):
                raise ValueError("private-prompt-and-token")
        with pytest.raises(ValueError):
            metrics.add("private-sql", 1)
        result = metrics.summary()
        assert result["sql_calls"] == 1 and result["provider_errors"] == 1
        assert "private" not in str(result) and "private" not in metrics.server_timing()
    finally:
        reset_timings(token)
    with measure("sql"):
        pass
    assert metrics.summary()["sql_calls"] == 1


def test_nested_and_concurrent_scopes_do_not_mix_requests():
    outer, token = begin_timings()
    try:
        with measure("sql"):
            pass

        def other():
            child, child_token = begin_timings()
            try:
                with measure("storage"):
                    pass
                return child.summary()
            finally:
                reset_timings(child_token)

        with ThreadPoolExecutor(max_workers=1) as pool:
            child = pool.submit(other).result()
        assert child["sql_calls"] == 0 and child["storage_calls"] == 1
        assert outer.summary()["storage_calls"] == 0
        inner, inner_token = begin_timings()
        with measure("sql"):
            pass
        reset_timings(inner_token)
        assert inner.summary()["sql_calls"] == 1 and outer.summary()["sql_calls"] == 1
    finally:
        reset_timings(token)
