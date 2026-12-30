# openfetch-derive

Runs that turn free NSW LiDAR (ELVIS, CC BY 4.0) into building outlines, roof heights and stepped buildings for
[OpenFetch](https://openfetch.earth). Results are published by OpenFetch as its own layers, credited "OpenFetch".

This repo holds only the run workflows; the method is private and is fetched at run time.

- **derive-roofs**: Actions > derive-roofs > Run workflow, with a name and an ELVIS zip link. Result: artifact `NAME-joined`, sealed.
- **derive-levels**: Actions > derive-levels > Run workflow, with a name, an ELVIS zip link and the area box. Result: artifact `levels-NAME`, sealed.
- **kerb-photo**: Actions > kerb-photo > Run workflow. Result: a sealed artifact for the OpenFetch team.

Everything a run makes is encrypted (`scripts/seal.sh`) before it is stored as an artifact: only the OpenFetch team can open it.

Needs two repository secrets: `RECIPE_TOKEN` and `RESULTS_KEY`. Never put a key or token in a file here.
Copied from the OpenFetch source (`tools/derive-runner/`); edit there, not here.
