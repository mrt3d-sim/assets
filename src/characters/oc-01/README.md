# oc-01

The character one can walk as: a young man in street wear, 1.85 m tall, in three outfits. An original character of the owner of this
repository. **He is not under the licences of this repository; nobody else may reuse him**: see [`raw/characters/LICENSE`](../../../raw/characters/LICENSE).

His Blender files, large pictures and movement recordings are not here. The finished files are, as inputs in `raw/characters/`, so that
`make all` works without the originals. `make characters` puts them into `dist/characters/`.

## Files

| File | For a computer | For a phone | Holds |
| --- | --- | --- | --- |
| `oc-01` | `.glb` | `.phone.glb` | him, the T-shirt, trousers, shoes, watch, chains |
| `oc-01-hoodie` | `.glb` | `.phone.glb` | the hoodie and the chains as they lie on it |
| `oc-01-jacket` | `.glb` | `.phone.glb` | the leather jacket and the chains as they lie on it |
| `oc-01-clips` | `.glb` | the same | 28 movements of the bones |

Limits: `character_*` in [`config/budget.yaml`](../../../config/budget.yaml). glTF axes, metres, soles on y = 0, he looks to +z. Pictures are KTX2,
numbers are packed with meshopt, so a loader needs both decoders.

## Using them in three.js

[`tools/preview/character.html`](../../../tools/preview/character.html) does all of this in about 100 lines.

- **One skeleton.** All files name the same 78 bones. The nets of a further top go onto the bones that are already there; the clips find the bones by name.
- **Notes of a net** (`userData`, in the file `extras`):
  - `size`: 0 the finest, 1, 2. Show one size at a time. Phone files begin at 1.
  - `tops`: the tops it is worn with (`tshirt`, `hoodie`, `jacket`); without it, every top. Bare arms go with the T-shirt, `hands` with the others.
  - `follows`: it has the first shapes of that net and no movement of its own: `net.morphTargetInfluences = leader.morphTargetInfluences`.
- **Shapes.** `collar` = 1 under the jacket (the hair at the neck lies closer), `blink`, `smile` (a slight one, for photos). `cloth.0`, `cloth.1` … move the clothes and chains.
- **Clothes that move.** The file of a garment has, for every clip, a clip of the same name with the strengths of its shapes. Play both as one:
  `new AnimationClip(name, -1, [...bones.tracks, ...clothes.tracks])`. When two clips are mixed, their clothes mix with them. A phone may leave them out.
- **Cloth seen from both sides.** For the back of a triangle three.js turns the direction of the surface round. In a fold that lies inside out it already looks
  at the eye, and turned round the cloth shines like metal there. One line of the shader mends it, for materials with `side === DoubleSide`:

  ```js
  const byEye = ShaderChunk.normal_fragment_begin.replace("gl_FrontFacing ?", "gl_FrontFacing || dot( vNormal, vViewPosition ) > 0.0 ?");
  material.onBeforeCompile = (shader) => { shader.fragmentShader = shader.fragmentShader.replace("#include <normal_fragment_begin>", byEye); };
  ```

- **Through his eyes.** Leave out `head`, `head-1`, `head-2`, `hair`, `hair-1` and `hair-2`; hands and watch are made to be looked at from 40 cm.

## Clips

| Clip | |
| --- | --- |
| `idle`, `idle-b`, `idle-c` | stands; `-b` shifts his weight, `-c` moves less |
| `wait`, `look-around`, `watch`, `phone`, `phone-call` | waits, looks round, looks at his watch, at a phone in his right hand, holds one to his right ear |
| `rail` | on an escalator, right hand on the handrail 1.05 m over his step |
| `controller` | both hands hold a controller before his chest |
| `sit-down`, `sit`, `stand-up` | on a seat 0.50 m high (`seat`) |
| `squat` | his squat for a photo |
| `card` | holds a card to a reader at his right; `tap` is when it touches, `until` when it leaves |
| `walk`, `walk-fast`, `jog`, `walk-back`, `step-left`, `step-right` | on the spot |
| `stairs-up`, `stairs-down` | on the spot, for steps of `tread` × `riser` |
| `jog-start`, `jog-stop`, `turn-left`, `turn-right`, `wave` | once, and then back to `idle`, or on into `jog` |

Phone, card and controller are not in the files.

Notes of a clip (`userData`), lengths in metres, times in seconds:

- `seconds`, `loop`; `speed` and `velocity`: how fast the ground passes under a loop on the spot. Play it at 0.85 to 1.15 of its own pace, no more: his feet would
  slide or he would hurry. Between `walk` (1.20 m/s) and `walk-fast` (1.46 m/s) mix the two.
- `beat`: the share of the loop at which his left foot is farthest in front. Lay two gaits on each other there before they are mixed.
- `way`, `turn`: where a single movement has taken him at its end, and how far it has turned him in degrees. The bone `root` carries him there; hand over to the next
  clip at that place and set `root` back.
- `first`, `past_nosing`: at the start of a loop on the stairs, the foot that takes the next step, and how far his origin is past the edge of a step.
- `lids`: how far the eyes stay closed (shape `blink`) while he looks down.

## Credits

- Names and axes of the bones: [Mesh2Motion](https://github.com/Mesh2Motion/mesh2motion-app), CC0.
- The data used in this project was obtained from mocap.cs.cmu.edu. The database was created with funding from NSF EIA-0196217.
  The recordings are not in this repository, only the finished movements on his own skeleton.

## Packing

`pack.ts` is the last step of a file: `node src/characters/oc-01/pack.ts <in.raw.glb> <out.glb>` turns pictures into KTX2 and numbers into meshopt.
The raw file says itself how. Tests: `tests/character-pack.test.ts` (the step), `tests/character.test.ts` (the finished files).
