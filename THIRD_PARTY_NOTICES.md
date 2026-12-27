# Component notices

DuelFrame source code is distributed under the [MIT license](LICENSE). The repository contains numeric interoperability tables and test vectors used to translate public card identifiers, script descriptions, commands and event fields. Identifiers and compatibility data do not grant a license to game software, artwork, prose, trademarks or other third-party content.

- [Agent Ladder SDK](https://github.com/tommy85/ygoagent-ladder/releases/tag/sdk-v1.9) is a separate dependency. Its release carries the SDK license and third-party notices. Install the published ZIP specified in `pyproject.toml`. There is no bundled copy of `ladder_sdk` in this repository.
- [Master Duel Extra Hand](https://github.com/Lloml/master-duel-extra-hand) is an external Windows dependency. Copyright (c) 2026 Lloml, MIT. The optional local packaging script keeps the Extra Hand license and its native reader notice with the supplied files. Retain both when assembling a bundle.
- [NumPy](https://numpy.org/) is a Python dependency for the service and frame conversions. [CPython](https://www.python.org/) is required at runtime. The optional Windows bundle uses the license file from the user-provided embeddable Python distribution.
- The optional desktop plugin references [MelonLoader](https://github.com/LavaGang/MelonLoader) from a separate test installation. The repository does not ship its binaries.

Use your own compatible game installation, rule data, YGOPro database and scripts. Yu-Gi-Oh! and Master Duel are the property of their respective rights holders. This project is independent of Konami.
