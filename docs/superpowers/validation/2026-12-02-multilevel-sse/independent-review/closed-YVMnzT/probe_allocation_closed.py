import sys, hashlib,json
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0,sys.argv[1]+'/scripts')
import quantum.sse_multilevel as sm
class AllocationBeforeGuard(Exception):pass
def guarded_range(*args):
 if len(args)==1 and args[0]>10000:raise AllocationBeforeGuard('default charge list constructed before memory guard')
 return range(*args)
sm.range=guarded_range
try: sm.prepare_multilevel_operators(SimpleNamespace(site_count=1,local_dimension=10000000,basis_count=1,terms=[]),{},1024**2)
except Exception as exc:print(type(exc).__name__,str(exc))
files=['sse_multilevel.py','sse_driver.py','thermal_driver.py','retained_operators.py','mps_charges.py','mpo_compiler.py']
Path(sys.argv[1]+'/source-hashes.json').write_text(json.dumps({name:hashlib.sha256((Path(sys.argv[1])/'scripts/quantum'/name).read_bytes()).hexdigest() for name in files},indent=2))

