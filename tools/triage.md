
## Triage of the top gaps (importer code: Waypoint upstream/main, `src/Launcher.Core/Pob/`)

Classes: IMPORTER (importer bug or gap), DATA (3.29 client lacks it), RULE (PoB vs server rule or assumption), OK (representation, not a loss).

| # | gap | evidence | where | class |
|---|---|---|---|---|
| 1 | Server stats: ChaosResist higher by exactly 60 | 13 of 40 builds; PoB's Config applies the campaign resistance penalty, the server character has none | n/a (PoB side) | RULE |
| 2 | ManaUnreserved / LifeUnreserved wrong in all 36 builds with reservation | the importer saves no active auras (`SetCol("active_auras", null)`); with the suite's 9-aura set it still fails: PoB reserves every enabled aura, herald and Purity, the server restores only the saved ones | PobSaveApplier.cs:581 | IMPORTER (save the build's enabled aura gems as active auras; check which ids the server accepts) |
| 3 | PoB stats assume charges, flasks, onslaught from `<Config>` | applying them (`derive_state`) lifted matching cells from 59% to 68%: resists, armour, movement speed | harness `layer2.py --state` | RULE (PoB assumption; the harness must apply the config) |
| 4 | Energy Blade weapons skipped, and with them the whole Weapon 1 skill group (Shield Charge, Leap Slam, Momentum, Faster Attacks...) | 3 builds, warned | PobItemBuilder.cs:472, :726 (item), :144-146 and :248 (group) | IMPORTER limitation (base is known; PoB text omits the calculated damage) |
| 5 | Item-granted skill groups (`source="Item:..."`, e.g. Death Walk from Bubonic Trail) not socketed, warning removed on purpose | 9 gem entries in 7 builds | PobBuildImporter.cs:466-468, PobItemBuilder.cs:144-145 | OK if the server item grants the skill; unverified |
| 6 | Cluster-jewel sockets (`Medium/Small Jewel Socket`, IsExpansion) absent from `passives` | 82+22 nodes in 33 builds; counts reconcile exactly with the saved cluster list | PobBuildImporter.cs:610 (skip), :660 `ClientClusterId` | OK (representation); whether jewels in them take effect is not checked here |
| 7 | Bloodline nodes (DescendancyKey) absent from `passives` | saved in `descendancy_nodes` instead | PobBuildImporter.cs:610-611 | OK |
| 8 | Individual affix rolls unknown: "reconstructed X and Y from the exported totals", "kept a value beyond the native roll" | warned in most builds (about 2 per build) | PobItemBuilder.cs:961-982, :1024 | RULE / data limit of the PoB export; likely contributor to Life, ES and Armour drift |
| 9 | Rare item names with no Words.dat match use the base name | cosmetic, warned | PobCatalogs.cs:1082 | OK |
| 10 | Life, ES, Armour, Evasion, regen, block off in 36 builds that have no layer-1 diff | Life 9, ES 16, Armour 17, Evasion 13, LifeRegen 25 of 40; 3 builds have unmet attribute requirements (items disabled by the game) | undetermined | needs bisecting per build in M2; candidates: #8, cluster-jewel decoding, timeless-jewel seeds (Lethal Pride, Elegant Hubris saved as 1 mod for 3 PoB lines), requirements, the alias keys for block and suppression |

Silent layer-1 loss found: 1 (Impossible Escape jewel in 1cc1d564c26c: 3 mod lines in PoB, 1 saved; no warning).
Not covered by layer 1 yet: gem level, mod values, links, jewel-to-socket placement, flask contents, bandit, tattoos.
