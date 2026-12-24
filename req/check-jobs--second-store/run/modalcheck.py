import asyncio, inspect, modal
from modal import dict as d
from modal._utils import grpc_utils as g
print("modal", modal.__version__)
import re
src = inspect.getsource(d)
i = src.find("class _Dict("); print(src[i:i+2600])
for n in ("async def put(", "async def items(", "async def get("):
    i = src.find(n); print("....", src[i:i+1300])
print("\n==== retry_transient_errors"); s = inspect.getsource(g)
for n in ("RETRYABLE_GRPC_STATUS_CODES", "class Retry", "def _retry_transient_errors", "async def retry_transient_errors"):
    i = s.find(n); print("....", s[i:i+3000 if "def" in n else i+700][:3000])
