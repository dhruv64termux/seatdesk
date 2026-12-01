import sqlite3

con = sqlite3.connect("seatdesk.db")
text = open("sql/reports.sql").read()
for chunk in text.split(";"):
    chunk = chunk.strip()
    if not chunk:
        continue
    label = chunk.splitlines()[0]
    print("\n" + label)
    cur = con.execute(chunk)
    print([d[0] for d in cur.description])
    for row in cur.fetchall():
        print(row)