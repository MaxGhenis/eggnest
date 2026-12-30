import datetime
from eggnest import models
class C(datetime.date):
    @classmethod
    def today(cls): return cls(2027,1,1)
models.date=C
