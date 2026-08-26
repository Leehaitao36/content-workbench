import sys
sys.path.insert(0, '.')
from modules import db
db.init_db()

# Record metrics for newly published content (ID=1)
# Data: views=0, likes=0, comments=0, shares=0, collects=0
db.insert_metric(1, views=0, likes=0, comments=0, shares=0, collects=0)
print("Metrics recorded for content 1")

# Also record for the earlier published content
db.insert_metric(2, views=1, likes=0, comments=0, shares=0, collects=0)
print("Metrics recorded for content 2 (earlier publish)")
