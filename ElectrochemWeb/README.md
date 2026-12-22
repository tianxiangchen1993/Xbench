# Electrochem Research Studio

Run `Start_Windows.bat` or `bash start_mac_linux.sh`, then open http://127.0.0.1:8765 in a local browser. Alternatively, install `requirements.txt` in a virtual environment and run `python run.py`.

Load the synthetic example or upload a CHI760E ZIP containing sample directories and matching TXT and BIN files. The reader handles cyclic voltammetry, linear sweep voltammetry and multi-current steps. The compressed upload limit is 100 MB and the expanded limit is 300 MB.

Check inferred CV cycles, reference potentials, measured units and experimental sequence. A completed step program alone does not demonstrate stability. The program records global metadata separately from sample-specific conditions. Check any area normalization, iR corrections, RHE conversion or kinetic interpretation independently.

Install originpro in the active Windows environment to generate an OPJU locally, or download the Origin import package. Full traces may differ from cycle-specific previews. The local workspace stores inputs, analysis tables, hashes and outputs per run. Keep it private and stop the server before moving these folders. The local server is intended for a single user.
