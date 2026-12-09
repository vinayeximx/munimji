"""Line coverage of nse/*.py while the unittest suite runs. Standard library only
(sys.monitoring, Python 3.12+), because coverage.py is not installed. Writes no files.

Run from C:\\Market:  python tests/coverage_report.py"""

import glob
import os
import sys
import types
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PKG = os.path.normcase(os.path.join(ROOT, "nse")) + os.sep
sys.path.insert(0, ROOT)


def executable_lines(code):
    lines = {ln for _, _, ln in code.co_lines() if ln}
    for c in code.co_consts:
        if isinstance(c, types.CodeType):
            lines |= executable_lines(c)
    return lines


def main():
    mon = sys.monitoring
    tool = mon.COVERAGE_ID
    mon.use_tool_id(tool, "nse-coverage")
    hit = {}

    def on_line(code, line):
        f = os.path.normcase(code.co_filename)
        if f.startswith(PKG):
            hit.setdefault(f, set()).add(line)
        return mon.DISABLE

    mon.register_callback(tool, mon.events.LINE, on_line)
    mon.set_events(tool, mon.events.LINE)
    suite = unittest.defaultTestLoader.discover(os.path.join(ROOT, "tests"))
    result = unittest.TextTestRunner(verbosity=1).run(suite)
    mon.set_events(tool, 0)
    mon.free_tool_id(tool)

    total_ex = total_hit = 0
    print("\n%-16s %6s %6s %7s" % ("module", "lines", "run", "cover"))
    for f in sorted(glob.glob(os.path.join(ROOT, "nse", "*.py"))):
        with open(f, encoding="utf-8") as fh:
            ex = executable_lines(compile(fh.read(), f, "exec"))
        h = hit.get(os.path.normcase(f), set()) & ex
        total_ex += len(ex)
        total_hit += len(h)
        print("%-16s %6d %6d %6.1f%%" % (os.path.basename(f), len(ex), len(h), 100.0 * len(h) / len(ex) if ex else 100))
    print("%-16s %6d %6d %6.1f%%" % ("TOTAL", total_ex, total_hit, 100.0 * total_hit / total_ex))
    print("(import-time lines such as def and class count as run)")
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main())
