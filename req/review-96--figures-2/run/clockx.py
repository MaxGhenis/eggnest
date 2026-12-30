import datetime, os
from eggnest import models
class C(datetime.date):
    @classmethod
    def today(cls): return cls(int(os.environ["CLOCKY"]),1,1)
models.date=C
