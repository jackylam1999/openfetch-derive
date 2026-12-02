"""kadiff.py base_dir new_dir: metres removed / added (1 m samples with no counterpart within 1.0 m) by council band and road"""
import json, sys, collections, numpy as np
from scipy.spatial import cKDTree
b = lambda d: 'none' if d is None else '<=1' if d <= 1 else '1-3' if d <= 3 else '>3'
A = json.load(open(sys.argv[1] + '/score.json')); B = json.load(open(sys.argv[2] + '/score.json'))
for name, X, Y in (('removed', A, B), ('added', B, A)):
    c = collections.Counter()
    for S in X:
        P = np.array([[r['x'], r['y']] for r in Y[S]]) if Y[S] else np.zeros((0, 2)); t = cKDTree(P) if len(P) else None
        for r in X[S]:
            if t is None or t.query([r['x'], r['y']])[0] > 1.0: c[(r['road'], b(r['d']))] += 1
    print(name, ' '.join(f'{k[0]}:{k[1]} {v} m' for k, v in sorted(c.items())))
