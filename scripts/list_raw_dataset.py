from pathlib import Path
p = Path('data/raw/"DataSet 10"')
if not p.exists():
    p = Path('data/raw') / 'DataSet 10'
if not p.exists():
    print('Dataset path not found:', p)
else:
    print('Dataset path:', p)
    count = 0
    for root, dirs, files in __import__('os').walk(p):
        for f in files[:50]:
            print(' -', f)
        count += len(files)
        if count > 200:
            break
    print('Total files seen in first 200 files check (approx):', count)
