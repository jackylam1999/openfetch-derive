# kerbvic: Victorian gap kerbs, run order (MGA zone 55, EPSG 7855)

Full commands of a version are in the version folder README (derived-layers/kerbs/vic-<date>/README.md). In order:
1. `KERB_AER=prob KERB_SPLAY_FAR=20 python3 -W ignore kerbvic/run_vic.py prep/<suburb> h4/<suburb>` (traced rings per suburb), then `join_vic.py`, `kerbaudit.py` + `drop_audit.py`.
2. Inputs for the gates, every 1 km cell the rings touch: `python3 kerbvic/gincells.py cells.txt gin` (Vicmap lots without road parcels, Vicmap roads),
   `python3 kerbvic/bld_overture.py cells.txt gin/bldo` (Overture roofs; `KERB_BLD_URL` names the release, see tiles.openfetch.earth/au/catalog.json),
   City of Melbourne kerbs (data.melbourne.vic.gov.au, dataset road-segments-with-surface-type, type "Road Kerb" or "Road Kerb & Or Channel") as com-kerbs.json.
3. **Lot-run rule (card vic-lotrun, P-lotrun), always before the gates:**
   `python3 -W ignore kerbguard.py kerbs-in.geojson.gz gin/lots gin/roads gin/bldo guards-cut.json --official com-kerbs.json --zones none --epsg 7855 --lotrun kerbs-vic.geojson.gz`
   leaves out every traced run of 15 m or more on a lot line (0.3 m), cut back to corner returns or kerbs within 3 m (kerblotrun.py). It writes kerbs-vic.geojson.gz and lotrun.json (per-line report).
4. Gates on kerbs-vic.geojson.gz: `kerbguard.py ... guards.json --epsg 7855 --lotrun /tmp/x.geojson.gz` (its lotrun must cut 0 lines), `kerbaudit.py ... --epsg 7855`, `KERB_EPSG=7855 kerbreview.py check`.
