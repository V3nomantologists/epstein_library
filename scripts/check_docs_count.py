import sqlite3
import sys

def main():
    try:
        conn = sqlite3.connect('data/database.db')
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM documents")
        count = cur.fetchone()[0]
        print(count)
    except Exception as e:
        print('ERROR', e)
        sys.exit(1)
    finally:
        try:
            conn.close()
        except:
            pass

if __name__ == '__main__':
    main()
