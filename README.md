# localexile-pob-import-harness

A test harness that imports Path of Building (PoB) builds with Waypoint's PoB importer into a scratch LocalExile
database, then compares what was imported with the build, and what the LocalExile server computes for the character
with PoB's own numbers. Servers and client stay stopped; only scratch copies are touched.

- Layer 1 (structure): the PoB XML against the rows the importer saved (items, gems, passives, config).
- Layer 2 (stats): the server's `character-stats` against the `<PlayerStat>` values PoB stored in the XML (or against
  headless PoB run on the same XML, "fair" mode), 1% tolerance.
- `tools/known-differences.json` lists mismatches that are understood; `--expect` passes or fails against it.
- PoB results are cached in `cache/` (git-ignored) so repeat runs are fast.

Not affiliated with LocalExile, Waypoint, Path of Building or Grinding Gear Games. A stat mismatch is a finding to
look into, not a verdict. MIT licensed.

## Needs
- A checkout of LocalExile with the parity suite's `PobHeadless` build and a built Gateway (`Debug`), and the
  parity test data.
- A checkout of Waypoint (the importer, `Launcher.Core`).
- PoB Community fork files for the headless runs.
- A corpus of PoB build XMLs: the pobredux corpus-public set (CC BY 4.0), https://github.com/pobredux/corpus-public
  (the corpus and game data are not part of this repository).
- .NET 10 SDK and Python 3.
- Layout: by default the scripts expect the checkouts next to this folder (`../LocalExile`, `../Waypoint`,
  `../corpus-public`). Set `POE_ROOT` to the folder that holds them to override.

## Pieces
- `src/` : .NET console `harness` (references Launcher.Core). `harness import|batch|check --root <scratch>`; writes the
  preview warnings/errors, the applied result and the characters list (`*.characters.json`) next to `--out`.
- `scratch/` : the "repo root" the importer needs: `data/client.db`, `data/world.db` (read for game data),
  `data/characters.db`, `data/auth.db` (written). `tools/setup_scratch.py` rebuilds it from the parity worktree's test
  data (`<POE_ROOT>/LocalExile/.claude/worktrees/parity/data`, SQLite backup copies; test account `parity` plus `parity2..N`;
  the password file is never read). Needs no `Client/`, no `Leagues/` (league Standard).
- `tools/pick_slice.py` : picks `slice-m1.txt` (40 builds, treeVersion 3_29, from `corpus-public/poe1`).
- `tools/run_import.py` : rebuilds scratch, one-process batch import -> `results/<tag>/import.json`.
- `tools/layer1.py` : structure diff, PoB XML (plain ElementTree) vs SQL on the scratch DB -> `layer1.json`.
- `tools/layer2.py` (default: `tools/layer2_fair.py`, like for like, `--expect` = pass/fail with `tools/known-differences.json`, `--auras` diagnostic; baseline in `results/m2/baseline.md`) ; `--legacy` is the old behaviour: server `character-stats` (parity worktree Gateway, `Game_CHARACTERS_DB`/`Game_AUTH_DB` on the scratch
  DB) vs `<PlayerStat>`, parity suite's `mapping.json`, 1% tolerance. `--auras` sets active auras on a copy as the suite
  does; `--state` also applies the charges/flasks/onslaught PoB's `<Config>` assumed (via `parity-run` +
  `PARITY_STATE_FILE`). -> `layer2*.json`.
- `tools/bisect.py` (m2): neutral variants (no gems, flasks off, no Kitava penalty, full pools) imported into
  `scratch-m2/`, server vs headless PoB on the same XML; `--set coarse|loo`. `tools/loo_report.py` summarises loo.
- `tools/PobHeadless/` : copy of the parity suite's PobHeadless source built here (the parity worktree's exe is stale:
  no `EB_Inflate`, timeless builds fail). `tools/pob/dump.lua` (harness copy), `tools/pob-sources/` (modifier sources,
  env `EB_MODS`), `tools/pob-reservations/` (skills PoB reserves for).
- `tools/reservation_check.py`, `tools/aura_single.py` : what saving active auras would give (copies of the m1 DB).
- Root causes of the m1 mismatches: `results/m2/rootcauses.md`.
- `tools/summary.py` : `results/<tag>/summary.md` + `gaps.json` (appends `tools/triage.md`).

## Run (from this folder)
```
dotnet build src -c Release                    # after changing the importer worktree
python -I tools/pick_slice.py                  # once
python -I tools/run_import.py --tag m1
python -I tools/layer1.py --tag m1
python -I tools/layer2.py --tag m1             # as imported
python -I tools/layer2.py --tag m1 --auras
python -I tools/layer2.py --tag m1 --state
python -I tools/summary.py --tag m1
```
The Gateway must be built (`LocalExile/.claude/worktrees/parity`, Debug). A stat mismatch is a finding, not a verdict.

Slice run (one process, 40 builds) is the sequence above. A full run uses `tools-m4/`: `select.py` and `m4_import.py`
for the batches, then `m4_l2.sh <n>` per batch, or `m5_run.py --sample N --tag m5/sample` for a random sample.
Run folders go to `scratch/<run-name>` (git-ignored).
`m5_run.py` prints a `TIMING` line per step (scratch, importer, layer 1, layer 2, weapon) and layer 2's log has its phases. One
batch of 77 builds takes about 40 s with the PoB cache warm (layer 2's Gateway chunks run six at a time; the client DB's
`Mods` table has no index, so lookups by Id go through `accounting.mod_row`, an in-memory index).

Neutral PoB run: `neutral_pob` removes every config input except `SHARED_INPUTS` (so all 'recently' toggles are off); PoB still implies 'Cast a Spell Recently' / 'Attacked Recently' from the main skill, so spell block from those is tagged in `known-differences.json` (`cast-spell-recently-*`, `bone-offering-spell-block`).

## Item accounting (tools-m4)
`tools-m4/accounting.py`, called by `layer1.py` for every item: each exported modifier line of the PoB XML is reduced to a
template and its numbers; each saved modifier (characters DB) is rendered through the client's own stat descriptions
(`client.db` `stat_descriptions`); per template the saved numbers must add up to the exported ones within the display
rounding. Findings: `acct-lost` (exported line, nothing saved), `acct-unexplained` (saved modifier no line shows),
`acct-mismatch` (numbers differ: a double count, a wrong roll). Scaling that can legitimately differ is explicit: the
item's catalyst quality and its "increased/reduced ... Modifier magnitudes" lines (a factor range per modifier kind) and a
tincture's effect and quality. Classified, not dismissed, each from evidence in the data: `acct-warned-lost` (an importer
"Skipped modifier" / "NOT imported" warning names the line or the item), `acct-gap-lost` / `acct-gap-unexplained` (the unique's
own definition in `world.db` has no such line / has this modifier that PoB's text does not show). Named data in the code:
`SILENT_STATS`, `PREFIX_STATS`, `HIDDEN_BY`, `EXTRA_DESCRIPTIONS` (tincture texts the table lacks), and `known_wording.json`
(written by `learn_wording.py`: only unambiguous one-to-one rewordings and stat texts seen in one item, never a gem name).
Tests: `python -I -m unittest discover -s tools-m4 -p "test_*.py"`.


## Requirement rounding: rows off by one against PoB
"Items and Gems have X% reduced Attribute Requirements" is scaled by the server in integer math rounded down, as the
client's requirement check does. PoB floors a float (`m_floor(req * (1 + X / 100))`), which comes out 1 lower for some
pairs: -30% at 90, 170 and 180; -32% at 75, 125, 150 and 175; -34% at 50, 100, 150 and 200 (PoB 65, server 66 at 100);
+40% at 45, 85, 90 and 165; +15% at 100, 180 and 200. A row where an item's attribute requirement or the item's
on/off state differs by one point at such a pair is this rounding, not a server bug; check the requirement against
both formulas before tagging it.
