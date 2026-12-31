# FX – particle effects for TM2020 items

Schema-driven editor for the particle effects of an item. An **empty** marked as *Particle FX*
(object panel ▸ `Particle FX` toggle, name infix `_particleFX_`) places one effect; it is edited in
**Blendermania ▸ ManipulationsV2 ▸ Particle FX** and written to the item config on export:

```json
"ParticleFx": [
  { "Name": "Smoke_particleFX_", "Variant": null,
    "Fx": { "format": "tm-fx/1", "vfx": { "$class": "CPlugFxSystem", "props": {}, "chunks": {} } } }
],
"Assets": [ { "Id": "SmokeAtlas", "Path": ".../SmokeAtlas.Texture.Gbx", "Type": "Bitmap" } ]
```

TM_GenericMapping (`FbxParticleFxConverter` / `ParticleFxConverter`) converts `Fx` into a
`CPlugFxSystem` and places it at the fbx node called `Name` (world transform of the empty).
Effects inside a variant collection get `Variant`.

## Schema (generated, never hand-authored)
`tools/gen_schema.py` reads GBX.NET's `.chunkl` files and writes `schema/base/*.json` (TM2020,
version-resolved) for every class reachable from the root `CPlugFxSystem`. Blender properties, UI,
import/export, validation and the template diff are all generated from it.

    python FX/tools/gen_schema.py --gbxnet /path/to/gbx-net

`schema/overlay/*.json` only adds what GBX.NET does not know (labels, ranges, `status`, `choices`,
`visible_if`) and survives regeneration. Field `status`: `verified` · `named` · `guess` · `unknown`
(`U01…`); the **Show** filter hides unknown fields by default.

## Assets
`CPlugBitmap` members of nodes (e.g. `CPlugParticleGpuModel.Bitmap`, `BitmapOverLife`) are pointers
to **Bitmap assets** of the asset library, exactly like the veget tree propagation bitmaps: on export
the asset is added to `ItemConfig.Assets` and the member holds its id. The converter references the
`.Texture.Gbx` as a file instead of embedding it.

`EffectNode.Sound` (sound emitter, Type 5) is a pointer to a **Sound asset** (`utils/SoundAssets.py`): its audio
file is stored in the library like an image, the export writes a `.Sound.Gbx` next to it (dotnet `convert-asset`,
AssetType Sound) or uses a copied game `.Sound.Gbx` as it is, and the item references it as a file
(converter `AssetType.Sound`, `schema.ARCHIVE_ASSET_REFS`). `U17` = Play once (1: one-shot when the node becomes
active, 0: repeats while active, cut when inactive; tested in game). The preview plays sound nodes while the
preview clock runs (`preview._sound_tick`, not positional).
Item import: referenced `.Sound.Gbx` files become Sound assets (`importer/assets.resolve_sound_asset`: the
library asset that exports the file, else a local asset using the file as it is).
Sound node fields (tested): U19 volume, linear, "4" = 100 %; U21 pitch + speed; U22 intensity input: picks the
file of a multi sound with InputMapping Scale (0 = first file); U17 play once. Sound asset variations = multi sound
(Random / By Intensity), fades = FadePlay / FadeStop (fade-out when the node turns inactive). Embedded sounds of
imported items are written to GbxAssets/ImportedSounds.

Not assets (by design, for now): material/shader/mesh references and anonymous (`Uxx`) bitmap
members of chunks – they are plain `.Gbx` path strings, empty by default.

## Workflow
1. Toggle *Particle FX* on an empty: the effect starts with a group root node (`Type 0`).
2. *Structure*: add effect nodes (`Emitter` adds Type 4 ▸ emitter ▸ sub-model ▸ GPU spawn + GPU model
   with schema defaults), select a row and edit it in *Selected node*.
3. Or **Import GBX** a game effect, e.g. `GameData/Stadium/MotionParticleEmitterModel/Fogger8M.ParticleModel.Gbx`
   (emitter, wrapped in an fx system) or a `*.FxSys.Gbx`, then pick your bitmap asset. The dotnet command
   `convert-fx-to-json` (TM_GenericMapping `ParticleFxJsonWriter`) writes it as `tm-fx/1`; named bitmaps keep their
   path (matched to an asset by name), every other reference is left empty. **Import JSON** loads a `tm-fx/1` file.
   *Use as template* highlights changes; unknown data is carried through as `extra`.
4. Export the item: effects with errors (root without type, non-bitmap asset) skip the item with a report.

## Wire format (`codec.py`)
Node: `{"$class", "props": {NamedMember: v}, "chunks": {"0x0915C000": {"Version": 2, "U01": v}}, "extra"?}`  
Struct: `{"$struct": "CPlugFxSystem.EffectNode", "props": {Member: v}}`. Child nodes/structs nest in place
of the member value (`null` = no node). Named → `node.<Name>`; `Unn` → `GetChunk<Chunk…>().Unn`.
Enums as ints, vectors as arrays, blobs as hex, refs as strings (asset id or .Gbx path), curves as
`{"version":3,"flags":int,"points":[[t,v]…]}` (flag bits: 1 step, 2 smooth, 0x10 hermite, 0x20 tangent).
Only fields whose GBX.NET condition holds are written (e.g. `EffectNode.Emitter` only for `Type == 4`).

## Expressions and variables (tested in game, details in `FxResearch/findings.md`)
* Variables: declare them in *Variables* with **Type 2** (float; Type 0 is bool and can't hold a number), default =
  U02 float bits; Min/Max (U09/U10) are not enforced. Assign with an *Update variable* node (Type 3). Variables read
  each other in any node order. U01 = ResetToDefaultIfInactive.
* Operators of equal precedence group **right to left** (`8-4-2` = 6, `12/8*4` = `12/(8*4)`); `&&` / `||` bind
  tighter than comparisons: write `(a < b) && (c < d)`. `!a` and the words `and`/`or` are ignored: use `not(a)`,
  `and(a, b)`. The preview (`fxexpr.py`) follows these rules.
* **Crash the game** (export refuses them, panel shows why): unknown functions (`fmod`, `cond`, `floor`...),
  names that are neither `Time`, `LodZMin`, `Period` nor a variable, updating an undeclared variable, nesting deeper than 128.
* Built-in inputs: `Time` (ms), `Period` (seconds per frame), `LodZMin` (camera distance, about 0.38 x (metres - 1), differs
  a little per camera). With *Input context* 789434368 also `UISequence`.
* Variable templates (*Insert Variables...*, `assets/templates/fx_variables`, `templates.insert_variables`): groups named
  `Variables: ...` with update nodes, put before the emitters. Shared groups (Camera, Speed) are added once; inserting a
  template twice gives a second set of variables with a number at the end. Their files are written by
  `FxResearch/tools/make_variable_templates.py`. The preview runs the updates once from the defaults, so variables that
  remember something ("seconds since") are only right in the game; *Camera Distance* in the preview sets LodZMin.
* Offsets, direction and hue are read when a particle spawns (an animated offset leaves a trail).
* `Time` (ms) matches moving groups only in the editor: in play mode the offset differs on every play, and a
  placement's Phase Offset does not shift fx. Fx can't follow moving parts in play mode.

## Known limits
* `EffectNode.Type` labels come from the members GBX.NET reads per type.
* Emitter node expressions (`EffectNode.U02`-`U15`, e.g. `float3(0,1,0)`, `1`, `0.5`) default to the values all Nadeo
  fx systems use; empty expressions make the effect invisible in game. `InputClassId`/`OutputClassId` default to
  0xFFFFFFFF like Nadeo's (uint32 fields are stored as signed bit pattern in Blender).
* `GxLightBall`, legacy curve refs and 64-bit ints are opaque (omitted).
* Particle empties inside instanced collections are not exported.

## Preview (approximate, `preview.py`)
*Particle FX ▸ Preview* (header checkbox) draws a viewport **overlay**: nothing is added to the scene,
nothing can be exported. Particles are simulated from the timeline time (scrub or press Play) and
drawn as camera facing sprites, for every GPU model of the effect, for the active or all fx empties.

| GBX field (GPU model) | Preview |
|---|---|
| `LifeMax`, `LifeVar01` | lifetime (s) and its randomness |
| `SizeMax`, `SizeVar01`, `SizeEndScale` | start size, randomness, linear size change over life |
| `Weight` x *Gravity scale* | gravity (Weight's meaning is a guess; scale 0 by default) |
| `Intensity` | sprite brightness |
| `IntensityFadeIn/Out`, `IntensityPower`, `IntensityVariation` | fade in/out as fraction of life, fade-out curve exponent, per particle brightness (*Fade (guess)*) |
| Effect node `U09` (forward axis) | emission direction in Trackmania axes (`float3(0,0,-1)` = Blender +Y of the empty) |
| GPU spawn `U04`, `U11`, `U12` | rate (1/s), speed (m/s), speed variation: found in game tests (*From GPU spawn*) |
| `Bitmap`, `TextureAtlasDimX/Y` | bitmap asset image; atlas cell over life / random / first (game behaviour unknown) |

Big scopes: at most *Max FX systems* placements are drawn (active, selected, then nearest to the view; the Preview
panel says "showing N of M"), and a redraw computes new work for ~40 ms only, then draws what is ready and continues
on the next redraws (activating a collection with 120 FX froze Blender for ~16 s before).

Rate, speed, spread and spawn shape are **preview-only** (the spawn fields are unknown) and never exported.
Not shown: effect node logic (conditions, sub systems, variables), `BitmapOverLife`, colour/hue, rotation,
blend modes, mesh/splash particles, lights. Files from the old particle-system preview get a cleanup button.

### Veget tree propagation
The same overlay animates the falling leaves of tree models (*Tree Model collection ▸ Show Propagation*,
shown when *Enable Propagation* is on), for every visible tree model of the scene: leaves spawn in a horizontal
disc of *Spawn Radius* around the *Emission Positions* (relative to the tree model's first mesh, location and rotation),
*Leaves Per Second* in total, fall inside the *Cone Half Angle* around straight down, *Leaf Size*,
*BaseColor* bitmap with a random *Atlas Grid* cell, and disappear at the tree mesh's height.
Rate factor, fall speed, leaf life and spin are preview-only (the game shows fewer leaves than *Leaves Per Second* suggests; defaults matched by eye: rate factor 0.1, leaf life 8 s) (no tree setting is known for how long leaves live).
Not used: *Ground Point Count* (meaning unknown) and the normal bitmap. *Scale Variation* is the tree's random size
(`ScaleVar01`), not a propagation setting.

## Naming, game phase, templates (2026-12-20)
- UI name is "FX" (was "Particle FX"): an FX system also holds sounds, conditions and variables. Internal names
  (`_particleFX_` infix, `ObjectProp.PARTICLE_FX`, `ItemConfig.ParticleFx`, templates/particle_fx) stay for old files.
- Preview > Game Phase simulates UISequence (Editor = no phase, Playing, Intro, Finish, EndRound, Podium); the
  simulation and variable caches are keyed by it.
- Checks: `IsEvent()` allowed with a warning (always true in items), `'UIInteraction'` is an error (crashes the
  editor). Sound nodes without a sound are left out on export (warning).
- Templates from tested recipes (generator `FxResearch/tools/make_addon_templates.py`): Firework Rocket, Podium
  Burst, Finish Fireworks, Smoke While Driving, Spiral Sprinkler.

## Master FX (shared system + variable overrides, 2026-12-21)
An fx empty can use another fx empty's system (`tm_fx.source`, *FX ▸ Master*, same file or linked) and store only
variable default overrides (`tm_fx.overrides`, name -> number). Its own system is freed (a 100-emitter fx costs
~0.6 MB per copy; a user costs a pointer and a few floats). Export (`api.export_fx`), checks, the preview and
*Export JSON* use the resolved document: the master's system with the overrides written as defaults (Type 2 = U02
float bits, Type 1 = U02 int, Type 0 = U01). Masters may themselves use a master (nearest override wins); loops
are refused. The panel lists the master's variables: pencil = override, loop arrow = follow the master again;
*Make Local* copies the resolved system into the empty. Overrides of names the master doesn't have are warnings.

    api = importlib.import_module(addon_package + ".FX.api")   # e.g. "blendermania-addon" or "bl_ext.user_default.blendermania"
    api.set_fx_source(item_fx, master_fx, {"Height": 120.0, "Hue": 0.3})   # replace=False keeps other overrides
    api.set_fx_overrides(item_fx, {"Delay": 500.0}, replace=False)
    api.fx_variables(item_fx)      # [(name, type, default from the master)]
    api.detach_fx_source(item_fx)  # own copy again

In game every item still gets a full fx system (the converter embeds it); there is no shared fx file.
