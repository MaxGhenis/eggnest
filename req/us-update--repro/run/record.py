"""The repo's own recorder, then a copy of what it wrote."""
import versions, sys, os, shutil
sys.path.insert(0, os.getcwd()+"/scripts")
import record_us_drawdown_fixture as r
r.main(); shutil.copy(r.FIXTURE, os.environ["OUT"])
