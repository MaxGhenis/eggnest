from importlib.metadata import version
import eggnest, policyengine_us, policyengine_core
GOT = (version("policyengine-us"), version("policyengine-core"))
PE = {"2.239.25": "new", "2.145.6": "old"}[GOT[0]]
assert GOT[1] == {"new": "3.49.43", "old": "3.37.2"}[PE], GOT
print("versions", GOT, eggnest.__file__, flush=True)
