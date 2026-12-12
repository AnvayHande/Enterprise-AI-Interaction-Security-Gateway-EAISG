from database.session import get_db
from sqlalchemy import text
db = next(get_db())
r = db.execute(text('SELECT name FROM sqlite_master WHERE type="index" AND tbl_name="requests"'))
print('requests:', [x[0] for x in r])
r = db.execute(text('SELECT name FROM sqlite_master WHERE type="index" AND tbl_name="findings"'))
print('findings:', [x[0] for x in r])
r = db.execute(text('SELECT name FROM sqlite_master WHERE type="index" AND tbl_name="audit_logs"'))
print('audit_logs:', [x[0] for x in r])