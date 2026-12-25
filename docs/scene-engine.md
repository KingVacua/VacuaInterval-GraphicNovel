# Scene engine: essentials, essences, vibes, and three depths

For the graphic novel Unacceptable. Jermont's rule of 2026-12-24 21:46 CT: every scene gets an engine that adds essentials, essences and vibes so the story shows more feeling and more detail in the foreground, the middle ground and the background. It uses the engines already built for the book of Vacua.

Inputs: `script/issue-NN/script.md`, `docs/art-review/issue-NN.json` (shot, angle, lens), and the book of Vacua engines below.
Output: `scenes/issue-NN.json` and `scenes/issue-NN-prompts.md`, one brief per panel, ready for the art prompt and for the lettering pass.

## 1. The five parts of a scene brief

**Essentials.** What the frame must show for the story to work: who, doing what, with which plot objects. Nothing else is allowed to carry plot weight. A panel with a missing essential fails the picture review.

**Essences.** What the moment feels like from inside the point-of-view character: the emotion in one word, the body signal that shows it (jaw, hands, breath, stillness), and one sensory detail that is not visual (a sound, a smell, a temperature, a texture). The essence never states the feeling in the caption unless the script already does.

**Vibes.** Light source and direction, weather, palette (three colours, warm or cold), grain or texture, and the dominant sound. Vibes follow the room, not the mood: a warm kitchen can hold a cold moment.

**Three depths.** Every panel names what sits in each depth, so the frame is built and not just generated:
- Foreground: the nearest object or body part, and how much of the frame it takes (a share of height, roughly).
- Middle ground: the subject and the action, the sharpest plane.
- Background: the place, and one live detail that belongs to the world and to nobody in the scene (a window, a lamp, a wall stain, a far animal, weather).
A depth may hold a person only when the script puts them there. Haze and darkness are valid background content.

**Continuity carry.** What passes from the last panel into this one: dirt, wet clothes, an injury, a held object. Only a story event changes it.

## 2. The book of Vacua engines it reuses

From `book/vacua/WORKING-BIBLE.md`:
- **Balance engine (section 6, wardrobe):** each faction has a uniformity score 0 to 10. The ity is about 8 in ritual settings and about 4 in public. Police and government about 6. Gangs, society, antiheroes about 2 to 4. Each panel names the score that governs the costumes on screen, and any deviation is logged with its reason.
- **Health and Condition Engine (section 7):** states Healthy, Damaged, Healing, Critical; an injury record with source, stage and window; a pain meter 0 to 10; a fatigue meter 0 to 10. 4+ pain means hesitation; 7+ means no intense action without a story reason. 5+ fatigue slows reactions; 8+ brings mistakes. Each scene carries the state of the character who carries it, and the frame shows the state where it can: a held shoulder, a hand on a wall, a slower turn.
- **Actions, Motives and Overrides (section 8):** the motive that drives the character in the scene, the override active against it, and any deferred breakdown with its stored cost and its limit (3 scenes or 2 days by default, 1 scene under danger). The essence of a scene is often the override winning or losing.
- **Wardrobe layers and persistence:** role, rank, belief, ego, aspiration, personal history. Damage and dirt persist until a story event allows change.

From `book/vacua/LIVING-WORLD-AND-DIVINITY-ADDENDUM.md`:
- **Comfort assessment:** physical and sensory comfort, security, freedom to leave, preferred position. It sets posture: who sits, who stands at the door, who has their coat still on.
- **Presences and ordinary life:** background people and animals have their own business, species-appropriate behaviour, and no secret plot meaning. The background detail is drawn from that, never from foreshadowing.
- **Interdisciplinary lenses:** only the ones that touch the frame: physiology (breath, sweat, wet cloth), material culture (tools, worn edges, cheap vs repaired), weather and ecology, sound.

## 3. Rules the engine enforces by machine

1. Every panel has all five parts; no part may be empty or say "none" except a depth that is honestly empty (darkness, rain, a wall).
2. Foreground, middle ground and background each hold at least one concrete noun from the frame's own words. No panel repeats the same three depths from the panel before it.
3. No essence states the emotion the script already prints in a caption; the essence is for the art, not for the text.
4. The uniformity score is a number 0 to 10; a deviation needs a reason.
5. Pain and fatigue are 0 to 10 integers; a panel that shows intense action with pain 7+ or fatigue 8+ refuses with the reason, unless the scene names the story reason.
6. Continuity carry is copied forward from the previous panel in the same issue unless an event changes it; the check reports any panel where carry goes blank without an event.
7. Spelling check: the same word is spelled one way across briefs (the continuity check's job).

## 4. Where it runs

- `scripts/scene_engine.py` reads the script and the art-review records, merges the scene data in `scenes/issue-NN.json`, writes `scenes/issue-NN-prompts.md`, and prints `ok (N panels, N briefs)` or one `Error:` line per problem.
- Called from the print pack next to `cinematic_check.py`, so the gate count stays the same.
- `book_rehearsal.py --break scene`: empty one layer and prove the check refuses it.

## 5. Built and used, 2026-12-24 21:50 CT

`book/unacceptable/scene-engine.py` builds the issue-01 scene data and all 48 panel briefs from the 12 pages of the script. `book/unacceptable/scenes/issue-01.json` and `issue-01-prompts.md` are the first real output. The issue-01 art prompts now carry the three depths and the essences, so the re-made panels and the eight missing ones are drawn from the engine.
