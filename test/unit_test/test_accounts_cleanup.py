"""Parallel test runs may deadlock while deleting their accounts; the helper repeats the deletion and nothing else."""
import pymysql
import pytest

from test.helpers.accounts import _retry_deadlock

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(("code", "failures", "calls"), [(1213, 2, 3), (1213, 9, 5), (1064, 1, 1)])
def test_only_a_deadlock_is_repeated(code, failures, calls):
    seen = []

    def delete():
        seen.append(1)
        if len(seen) <= failures:
            raise pymysql.err.OperationalError(code, "refused")

    if calls > failures:
        _retry_deadlock(delete)
    else:
        with pytest.raises(pymysql.err.OperationalError):
            _retry_deadlock(delete)
    assert len(seen) == calls
