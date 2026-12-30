# rvt: the Revit reader OpenFetch runs in the browser

`ofrvt.wasm` is the open-source Revit reader [rvt-rs](https://github.com/DrunkOnJava/rvt-rs) (crate `rvt`, commit 1778255 of 28 Dec 2026, Apache-2.0, see
LICENSE and NOTICE here) compiled to WebAssembly behind a thin wrapper. OpenFetch loads it through jsDelivr, pinned to one commit
and checked against its hash, and runs it inside the user's browser tab: a survey file is never uploaded. The module has no
network access. Not affiliated with Autodesk.
