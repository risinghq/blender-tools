import sys

from blender_tools.core.runner import TAIL, stream

LOUD_FAILURE = """
import sys
sys.stderr.write("Traceback (most recent call last):\\nValueError: the real cause\\n")
sys.stderr.flush()
for i in range(3 * {tail}):
    print(f"bake: frame {{i}}")
sys.exit(1)
"""


def test_a_failure_keeps_its_traceback_after_the_progress_lines_that_followed_it():
    code, tail = stream(
        [sys.executable, "-c", LOUD_FAILURE.format(tail=TAIL)], show=lambda line: None
    )

    assert code == 1
    assert "ValueError: the real cause\n" in tail
    assert tail[-1] == f"bake: frame {3 * TAIL - 1}\n"
