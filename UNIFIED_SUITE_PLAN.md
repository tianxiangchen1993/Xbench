# Suite integration plan

The launcher brings together independent scientific workflows. Each reader owns its file conventions. The shared core carries sample identity, physical units, source provenance and measurement uncertainty. Technique modules remain responsible for choosing an appropriate processing model.

| Stage | Shared behavior | Checks specific to the measurement |
| --- | --- | --- |
| Discover | Identify supported files and retain the original inputs | Recognize data columns, detector conventions and companion files |
| Review | Show candidate sample groups and diagnostics | Check energy and k weights, diffraction axes, Qmax, cycles and references |
| Process | Apply explicit settings and preserve provenance | Separate measured, fitted and derived curves |
| Plot | Review units, range, legend and grouping | Retain individual format and layer semantics |
| Export | Check the saved artifacts and report missing items | Test native graphs and editable report objects on supported hosts |

An integration should first reproduce the original reader output on a controlled dataset. Introduce shared controls incrementally and compare the plotted arrays, uncertainty columns, units and reopened exports after each change. File-selection and editable-report coverage vary by tool. The full native layout workflow is documented in the Origin-draw guide.
